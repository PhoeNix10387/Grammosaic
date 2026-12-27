"""Read one split of a frozen validation result without training again."""

from typing import Literal

from pydantic import Field, JsonValue, model_validator

from grammosaic.errors import NotFoundError
from grammosaic.platform.contracts import Model


class ValidationRead(Model):
    result_ref: str = Field(min_length=1)
    protocol: Literal["within_group", "held_out_family", "held_out_area"]
    scope: Literal[
        "paired",
        "unsupported",
        "no_training_targets",
        "no_comparable_predictors",
        "excluded",
        "missing",
        "training",
        "test",
    ]
    fold: int | None = Field(None, ge=0)
    search: str = ""
    offset: int = Field(0, ge=0)
    limit: int = Field(30, ge=1, le=100)

    @model_validator(mode="after")
    def split(self):
        if (self.fold is not None) != (self.scope in {"test", "training"}):
            raise ValueError("Choose a fold only when reading a training or test set.")
        return self


class ValidationCase(Model):
    unit_id: str
    original: dict[str, JsonValue]
    group: str | None = None
    fold: int | None = None
    observed: JsonValue = None
    baseline: dict[str, JsonValue] | None = None
    informative: dict[str, JsonValue] | None = None
    unsupported_reason: str | None = None
    shared_endpoints: list[str] = Field(default_factory=list)


class ValidationPage(Model):
    total: int
    members: list[ValidationCase]
    group: str | None = None
    partition: int | None = None
    training_count: int | None = None
    test_count: int | None = None


def validation_value(saved, research_id, result_ref):
    if (
        saved.get("research_id") != research_id
        or saved.get("result_ref") != result_ref
        or saved.get("tool") != "exploration.masked_prediction"
        or saved.get("status") != "ok"
    ):
        raise NotFoundError("没有找到这项研究的预测检验。")
    return saved["data"]["value"]


def validation_summary(value):
    return {
        key: value[key]
        for key in (
            "target",
            "predictors",
            "target_kind",
            "protocols",
            "seed",
            "neighbor_count",
            "target_units",
            "known_target_units",
        )
    }


def _training(folds, selected, membership):
    # Each eligible target is held out once. Partition complements reconstruct
    # training membership, never scores for a different fold.
    for fold in folds:
        same_group = fold["group"] == selected["group"]
        if membership == "other_groups":
            include = not same_group
        elif membership == "other_partition_same_group":
            include = same_group and fold["partition"] != selected["partition"]
        else:
            raise NotFoundError("这份结果没有可核对的训练划分。")
        if include:
            for case in fold["predictions"]:
                yield case["unit_id"], fold["group"], None, {"observed": case["observed"]}


def _cases(value, query, division, folds, selected):
    if query.scope == "training":
        yield from _training(
            folds, selected, value["protocols"][query.protocol]["training_membership"]
        )
    elif query.scope in ("missing", "excluded"):
        ids = (
            value["details"]["missing_target_unit_ids"]
            if query.scope == "missing"
            else division["excluded_unknown_group_unit_ids"]
        )
        for unit in ids:
            yield unit, None, None, {}
    else:
        for index, fold in enumerate(folds):
            if selected is not None and index != query.fold:
                continue
            for case in fold["predictions"]:
                reason = case["unsupported_reason"]
                if (
                    query.scope == "test"
                    or (query.scope == "paired" and not reason)
                    or (query.scope == "unsupported" and reason)
                    or reason == query.scope
                ):
                    yield case["unit_id"], fold["group"], index, case


def validation_page(value, query: ValidationRead):
    details = value["details"]
    division = details.get(query.protocol)
    if division is None:
        raise NotFoundError("未保存这个检验方案。")
    folds = division["folds"]
    if query.fold is not None and query.fold >= len(folds):
        raise NotFoundError("找不到指定的检验分组。")
    selected = folds[query.fold] if query.fold is not None else None
    pattern = query.search.strip().casefold()
    members = []
    total = count = 0
    for key, group, index, case in _cases(value, query, division, folds, selected):
        count += 1
        original = details["target_observations"].get(key, {})
        if pattern and not any(
            pattern in str(field).casefold() for field in (key, group or "", *original.values())
        ):
            continue
        total += 1
        if total <= query.offset or len(members) >= query.limit:
            continue
        shared = (
            folds[index].get("test_units_sharing_training_endpoint", {})
            if index is not None
            else {}
        )
        members.append(
            ValidationCase(
                unit_id=key,
                original=original,
                group=group,
                fold=index,
                observed=case.get("observed"),
                baseline=case.get("baseline"),
                informative=case.get("informative"),
                unsupported_reason=case.get("unsupported_reason"),
                shared_endpoints=[axis for axis, ids in shared.items() if key in ids],
            )
        )
    page = ValidationPage(total=total, members=members)
    if selected is not None:
        page.group = selected["group"]
        page.partition = selected["partition"]
        page.training_count = selected["train_unit_count"]
        page.test_count = len(selected["test_unit_ids"])
        if count != (page.training_count if query.scope == "training" else page.test_count):
            raise NotFoundError("原件中的分组范围与保存的数量不一致。")
    return page


def read_validation(service, owner, research_id, query):
    from grammosaic.research.evidence_readings import read_saved_evidence

    saved = read_saved_evidence(service, owner, research_id, query.result_ref)
    return validation_page(validation_value(saved, research_id, query.result_ref), query)
