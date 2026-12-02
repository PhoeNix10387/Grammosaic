"""Save an editable research plan with its chosen materials, design and reasons."""

from copy import deepcopy
from uuid import uuid4

from grammosaic.app.storage import TaskRow
from grammosaic.errors import ConflictError, StaleVersionError
from grammosaic.research import choices
from grammosaic.research.materials import derive_scope, same_plan_materials
from grammosaic.research.objects import ChoiceOrigin, PlanDefinition
from grammosaic.research.operation_basis import record_operation, resolve_basis


def save_plan_in_session(
    service, session, owner, research_id, command, plan_id=None, *, origin=None
):
    from grammosaic.research.objects import WorkspacePlan

    record = service.owned(session, owner, research_id)
    from grammosaic.research.autoresearch import active_for_task

    source_task = session.get(TaskRow, origin.task_id) if origin and origin.task_id else None
    active_for_task(record, source_task)
    choices.validate_references(session, research_id, command.evidence_refs, service=service, owner=owner)
    basis = resolve_basis(session, record, command.operation_basis)
    existing = service.plan_from_record(record, plan_id) if plan_id else None
    if existing is not None and command.expected_version != existing["version"]:
        raise ConflictError("此方案已修改；其他方案和背包不受影响。")
    variables = [v.model_dump(mode="json") for v in command.variables]
    registry = {v["id"]: v for v in record.payload["materials"]}
    from grammosaic.research.materials import same_material

    if any(not same_material(registry.get(v["id"]), v) for v in variables):
        raise ConflictError("方案必须选取当前研究中确切保存的材料")
    variables = [registry[v["id"]] for v in variables]
    service.validate_measurements(record, [v["measurement"] for v in variables])
    selected = {v["measurement"]["id"]: v["measurement"]["sha256"] for v in variables}
    if len(selected) != len(variables):
        raise ConflictError("方案变量不能重复。")
    definition = command.definition.model_copy(deep=True)
    objective = command.objective.model_copy(deep=True)
    if existing:
        old_variables = {
            v["measurement"]["id"]: v["measurement"]["sha256"] for v in existing["variables"]
        }
        removed = set(old_variables) - selected.keys()
        changed = {
            key
            for key in old_variables.keys() & selected.keys()
            if old_variables[key] != selected[key]
        }
        if definition.y_id in removed or (
            definition.y_id in changed
            and definition.y_codes == existing["definition"]["y_codes"]
        ):
            definition.y_codes = {}
            if definition.y_id in removed:
                definition.y_id = None
        # Only inherited choices lose their meaning when a source changes.
        previous_terms = {t["variable_id"]: t for t in existing["definition"]["terms"]}
        definition.terms = [
            term
            for term in definition.terms
            if term.variable_id not in removed
            and not (
                term.variable_id in changed
                and term.model_dump(mode="json") == previous_terms.get(term.variable_id)
            )
        ]
        objective.focus_variable_ids = [
            identity for identity in objective.focus_variable_ids if identity not in removed
        ]
    referenced = {term.variable_id for term in definition.terms}
    if definition.y_id is not None:
        referenced.add(definition.y_id)
    if not referenced | set(objective.focus_variable_ids) <= selected.keys():
        raise ConflictError("方案采用或关注的变量必须属于该方案。")
    from grammosaic.research.measurement_interpretations import saved_reading, store_for
    from grammosaic.research.plan_defaults import adopt_starting_design

    material_by_measurement = {item["measurement"]["id"]: item for item in variables}

    def read_variables(identities):
        store = store_for(session)
        readings = [
            saved_reading(store, research_id, material_by_measurement[identity])
            for identity in identities
        ]
        if any(reading is None for reading in readings):
            raise ConflictError("方案材料缺少实际采用，请重新取用该材料。")
        return readings

    sides = {item["measurement"]["id"]: item["scope"]["kind"] for item in variables}
    if definition.y_id and sides[definition.y_id] != "language":
        raise ConflictError("当前 Y 必须为语言侧测量")

    definition = adopt_starting_design(
        definition,
        selected,
        read_variables,
        newly_added=[
            identity
            for identity in selected
            if identity not in {v["measurement"]["id"] for v in existing["variables"]}
        ]
        if existing
        else list(selected),
        category_selections={
            item["measurement"]["id"]: item.get("included_codes") for item in variables
        },
    )
    if (
        definition.family_heterogeneity
        and definition.family_heterogeneity.coefficient
        and definition.family_heterogeneity.coefficient.focal_variable_id
        not in {term.variable_id for term in definition.terms}
    ):
        focal = definition.family_heterogeneity.coefficient.focal_variable_id
        if not existing or focal not in {
            term["variable_id"] for term in existing["definition"]["terms"]
        }:
            raise ConflictError("语系变系数的关注变量必须为方案中的 X。")
        definition.family_heterogeneity = (
            definition.family_heterogeneity.model_copy(update={"coefficient": None})
            if definition.family_heterogeneity.intercept_prior is not None
            else None
        )
    if (
        definition.family_decomposition
        and definition.family_decomposition.focal_variable_id
        not in {term.variable_id for term in definition.terms}
    ):
        focal = definition.family_decomposition.focal_variable_id
        if not existing or focal not in {
            term["variable_id"] for term in existing["definition"]["terms"]
        }:
            raise ConflictError("语系分解的关注变量必须为方案中的 X。")
        definition.family_decomposition = None
    if (
        not any(sides[term.variable_id] == "society" for term in definition.terms)
        and definition.parameters.spatial is None
    ):
        definition.society_collection_id = None
    value = WorkspacePlan(
        id=plan_id or str(uuid4()),
        title=command.title,
        question=command.question,
        objective=objective,
        outputs=command.outputs,
        version=existing["version"] + 1 if existing else 1,
        variables=command.variables,
        scope=derive_scope(
            [
                material
                for material in command.variables
                if material.measurement.id
                in {definition.y_id, *[t.variable_id for t in definition.terms]}
            ],
            strict=False,
        ),
        definition=definition,
    ).model_dump(mode="json")
    value["choice_reasons"] = choices.update_reasons(
        existing,
        value,
        command.reason,
        command.evidence_refs,
        origin or ChoiceOrigin(actor="user"),
    )
    if existing:
        same_preparation_inputs = (
            same_plan_materials(existing, value)
            and existing["definition"]["y_id"] == value["definition"]["y_id"]
            and existing["definition"]["society_collection_id"]
            == value["definition"]["society_collection_id"]
        )
        if same_preparation_inputs:
            value["preparation_job_id"] = existing["preparation_job_id"]
            if existing["definition"] == value["definition"]:
                value["analysis_plan_id"] = existing["analysis_plan_id"]
    from grammosaic.research.analyses import register, register_method_executions

    analysis_id = register(
        record,
        "workspace_plan_ids",
        value["id"],
        command.analysis_id,
        title=value["title"],
        question=value["question"],
    )
    register_method_executions(session, record, existing or value, analysis_id)
    service.replace_plan(record, value)
    record_operation(
        session,
        record,
        operation_id=command.operation_id,
        operation="analysis_configuration_saved",
        basis=basis,
        inputs=variables,
        before={"plan_id": existing["id"], "version": existing["version"]}
        if existing
        else None,
        after={
            "plan_id": value["id"],
            "version": value["version"],
            "definition": value["definition"],
        },
        targets=[{"kind": "plan", "id": value["id"]}],
        origin=origin,
    )
    session.flush()
    return value


def update_dependence_in_session(service, session, record, command, *, origin):
    """Revise selected dependence blocks against the locked, saved plan."""
    existing = service.plan_from_record(record, command.plan_id)
    if existing["version"] != command.expected_version:
        raise StaleVersionError("此方案已修改，请使用当前版本修改依赖配置。")

    updated = deepcopy(existing)
    definition = updated["definition"]
    changes = []
    for update in command.updates:
        target = (
            definition.setdefault("parameters", {})
            if update.field in {"phylogeny", "spatial"}
            else definition
        )
        before = target.get(update.field)
        after = update.value.model_dump(mode="json") if update.value is not None else None
        if before != after:
            target[update.field] = after
            changes.append({"field": update.field, "before": before, "after": after})

    frozen = {key: existing.get(key) for key in ("preparation_job_id", "analysis_plan_id")}
    receipt = {
        "id": existing["id"],
        "version": existing["version"],
        "changes": changes,
        "previous_frozen_binding": frozen,
    }
    if not changes:
        return receipt

    rationale = command.rationale
    reason = rationale.reason if rationale else ""
    evidence_refs = rationale.evidence_refs if rationale else []
    choices.validate_references(
        session, record.id, evidence_refs, service=service, owner=record.owner_id
    )
    if any(change["field"].startswith("family_") for change in changes):
        candidate = PlanDefinition.model_validate(definition)
        terms = {term.variable_id for term in candidate.terms}
        family = candidate.family_heterogeneity
        decomposition = candidate.family_decomposition
        if (
            (family and family.coefficient and family.coefficient.focal_variable_id not in terms)
            or (decomposition and decomposition.focal_variable_id not in terms)
        ):
            raise ConflictError("语系依赖配置的关注变量必须为此方案的 X。")

    # An intercept-only model uses society observations only with spatial dependence.
    if not definition.get("terms") and any(
        change["field"] == "spatial"
        and (change["before"] is None) != (change["after"] is None)
        for change in changes
    ):
        updated["preparation_job_id"] = None
    updated["analysis_plan_id"] = None
    updated["version"] += 1
    updated["choice_reasons"] = choices.update_reasons(
        existing,
        updated,
        reason,
        evidence_refs,
        origin,
        fields=(
            "definition.parameters",
            "definition.family_heterogeneity",
            "definition.family_decomposition",
        ),
    )
    service.replace_plan(record, updated)
    receipt["version"] = updated["version"]
    record_operation(
        session,
        record,
        operation_id=command.operation_id,
        operation="analysis_configuration_saved",
        basis=resolve_basis(session, record, None),
        before={"plan_id": existing["id"], "version": existing["version"], **frozen},
        after=receipt,
        targets=[{"kind": "plan", "id": updated["id"]}],
        origin=origin,
    )
    return receipt
