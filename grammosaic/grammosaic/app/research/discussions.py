"""Freeze owned scientific values and their exact query without adopting visual filters."""

from grammosaic.app.research.discussion_contracts import (
    InclusionDiscussionSnapshot,
    PredictiveDiscussionSnapshot,
    ResultDiscussionSnapshot,
    WideDiscussionSnapshot,
)
from grammosaic.errors import ConflictError


def selected_category_differences(scientific, selection):
    availability = scientific.get("category_probabilities") or {}
    probabilities = availability.get("result") or {}
    term = next(
        (
            term for term in scientific["input"]["terms"]
            if term["variable_id"] == selection.variable_id
        ),
        {},
    )
    codes = {level["code_id"] for level in term.get("levels", [])}
    decomposition = scientific.get("family_decomposition") or {}
    if (
        availability.get("status") != "complete"
        or probabilities.get("input_id") != scientific["input"]["input_id"]
        or probabilities.get("result_id") != scientific["result_id"]
        or len(codes) <= 2
        or decomposition.get("focal_variable_id") == selection.variable_id
    ):
        raise ConflictError("原结果没有可供选择的类别概率差矩阵。")
    indexed = {}
    for item in probabilities["differences"]:
        if item["variable_id"] == selection.variable_id:
            pair = (item["from_code_id"], item["to_code_id"])
            indexed.setdefault(pair, []).append(item)
    selected = []
    for cell in selection.cells:
        pair = (cell.from_code_id, cell.to_code_id)
        matches = indexed.get(pair, [])
        if len(matches) != 1 or not codes.issuperset(pair):
            raise ConflictError("所选单元格不能在原概率差矩阵中唯一定位。")
        selected.append(matches[0])
    return selected


def freeze_discussion(researches, owner, research_id, request, view):
    view = dict(view)
    if request.kind in {"preparation", "missingness", "wide", "inclusion"}:
        for key in tuple(view):
            if key.startswith("analysis_"):
                view[key] = None
    if request.kind == "wide":
        from grammosaic.app.preparations.wide import read
        from grammosaic.app.preparations.wide_contracts import WideSummaryRequest

        summary = WideSummaryRequest.model_validate(
            request.read.model_dump(exclude={"offset", "limit"})
        )
        value = read(
            researches.frozen_reviews,
            owner,
            research_id,
            request.preparation_job_id,
            summary,
            "summary",
        )
        if request.row_ids is not None:
            from grammosaic.app.preparations.wide_contracts import OwnedWidePage

            rows = []
            offset = 0
            while True:
                page = OwnedWidePage.model_validate(
                    read(
                        researches.frozen_reviews,
                        owner,
                        research_id,
                        request.preparation_job_id,
                        request.read.model_copy(update={"offset": offset, "limit": 500}),
                        "page",
                    )
                )
                rows.extend(page.value.rows)
                if page.value.next_offset is None:
                    break
                offset = page.value.next_offset
            selected = set(request.row_ids)
            if selected - {row["row_id"] for row in rows}:
                raise ConflictError("所选原观察行不属于原资料查询范围。")
            rows = [row for row in rows if row["row_id"] in selected]
            members = page.model_copy(
                update={
                    "value": page.value.model_copy(
                        update={
                            "rows": rows,
                            "total": len(rows),
                            "offset": 0,
                            "limit": max(1, len(rows)),
                            "next_offset": None,
                        }
                    )
                }
            )
        else:
            members = read(
                researches.frozen_reviews,
                owner,
                research_id,
                request.preparation_job_id,
                request.read,
                "page",
            )
        snapshot = WideDiscussionSnapshot(request=request, value=value, members=members)
        view.update(center="preparation", preparation={"id": request.preparation_job_id})
    elif request.kind == "inclusion":
        from grammosaic.app.relationships.inclusion_contracts import InclusionPredictiveRequest

        service = researches.inclusions
        value = service.read(owner, research_id, request.job_id, request.read, "result")
        members = service.read(owner, research_id, request.job_id, request.read, "members")
        predictive = (
            service.read(
                owner,
                research_id,
                request.job_id,
                InclusionPredictiveRequest(
                    inclusion_input_id=request.read.inclusion_input_id,
                    content_result_id=request.read.content_result_id,
                    kind=request.prediction_kind,
                ),
                "predictive",
            )
            if request.prediction_kind
            else None
        )
        snapshot = InclusionDiscussionSnapshot(
            request=request, value=value, members=members, predictive=predictive
        )
        view.update(center="exploration", preparation=None)
    elif request.kind == "predictive":
        relationships = researches.relationships
        original = relationships.input(owner, research_id, request.input_job_id, request.input_id)
        value = relationships.predictive_review(
            owner,
            research_id,
            request.input_job_id,
            request.input_id,
            request.prediction_kind,
            request.result_handle,
            request.content_result_id,
        )
        selected = None
        if request.group is not None:
            candidates = (
                []
                if value.value is None
                else [
                    i
                    for i, group in enumerate(value.value.groups)
                    if group.dimension == request.group.dimension
                    and group.variable_id == request.group.variable_id
                    and group.value == request.group.value
                ]
            )
            if len(candidates) != 1:
                raise ConflictError("所选分组不属于原预测检查，或不能唯一定位。")
            selected = candidates[0]
        if request.check_id is not None:
            checks = () if value.value is None else value.value.checks
            if sum(check.check_id == request.check_id for check in checks) != 1:
                raise ConflictError("所选检查不属于原预测结果，或不能唯一定位。")
        snapshot = PredictiveDiscussionSnapshot(
            request=request,
            value=value,
            selected_group_index=selected,
            selected_check_id=request.check_id,
        )
        view.update(
            center="analysis",
            analysis_plan=original["plan"]["id"],
            analysis_revision=original["plan"]["revision"],
            analysis_contract=original["plan"]["specification"]["version"],
            analysis_input_job=request.input_job_id,
            analysis_input_id=request.input_id,
            analysis_result=request.result_handle,
            analysis_content_result_id=request.content_result_id,
        )
    else:
        value = researches.relationships.result(
            owner, research_id, request.result_handle, request.input_id, request.content_result_id
        )
        if request.contrast_index is not None and request.contrast_index >= len(
            value["value"]["contrasts"]
        ):
            raise ConflictError("选择的对比不属于原结果。")
        family = (
            researches.relationships.family_comparison(
                owner,
                research_id,
                request.result_handle,
                request.input_id,
                request.content_result_id,
                request.family_comparison,
            )
            if request.family_comparison is not None
            else None
        )
        cells = (
            selected_category_differences(value["value"], request.category_difference_selection)
            if request.category_difference_selection is not None
            else None
        )
        captured = value
        if cells is not None or request.contrast_index is not None or family is not None:
            from grammosaic.modeling.methods.result_semantics import adopted_definition, matched_probability_difference
            from grammosaic.errors import GrammosaicError
            from grammosaic.research.result_selection import select_result

            scientific = value["value"]
            if request.contrast_index is not None:
                saved = (scientific.get("category_probabilities") or {}).get("result") or {}
                matched = matched_probability_difference(saved, scientific["contrasts"][request.contrast_index]["definition"])
                if matched:
                    cells = [matched[1]]
            outcome = scientific["input"]["outcome"]["variable_id"]
            try:
                definition = adopted_definition(researches.relationships.measurement(
                    owner, research_id, value["input_job_id"], request.input_id, outcome
                ))
            except (GrammosaicError, FileNotFoundError):
                definition = {"status": "unavailable"}
            captured = select_result(value, request, cells or [], definition, family)
        snapshot = ResultDiscussionSnapshot(
            request=request, value=captured, family_comparison=family, category_differences=cells
        )
        view.update(
            center="analysis",
            analysis_plan=value["plan"]["id"],
            analysis_revision=value["plan"]["revision"],
            analysis_contract=value["plan"]["specification"]["version"],
            analysis_result=request.result_handle,
            analysis_input_job=value["input_job_id"],
            analysis_input_id=request.input_id,
            analysis_content_result_id=request.content_result_id,
        )
    if request.kind == "predictive":
        snapshot.target = {key: value for key, value in view.items() if key.startswith("analysis_")}
    return snapshot.model_dump(mode="json"), view


def material_reading_reference(payload, identity, *, record=None):
    from grammosaic.research.measurement_interpretations import material_in, store_for

    material = material_in(payload, identity)
    reference = material.get("adoption")
    if reference is not None:
        from sqlalchemy.orm import object_session

        from grammosaic.data.measurements.models import ContentReference

        if record is None:
            raise ConflictError("材料附件需要原研究的精确采用内容。")
        try:
            adoption = store_for(object_session(record)).adoption_content(
                record.id, ContentReference.model_validate(reference)
            )
        except (KeyError, ValueError) as error:
            raise ConflictError("材料附件的原采用内容不可读取，请重新选择材料。") from error
        if adoption.measurement.id != material["measurement"]["id"]:
            raise ConflictError("材料附件采用内容与测量不一致。")
        return {
            "measurement": adoption.measurement.model_dump(mode="json"),
            "interpretations": [ref.model_dump(mode="json") for ref in adoption.interpretations],
        }
    # Saved legacy attachments retain their own reading directory entry.
    return payload.get("measurement_readings", {}).get(identity)


def reference_material_payload(payload, query, *, record=None):
    """Resolve explicit preview copies before freezing their scientific content."""
    if query.input_materials is None:
        return payload
    from sqlalchemy.orm import object_session

    from grammosaic.research.materials import execution_materials

    if record is None:
        raise ConflictError("材料附件需要原研究的精确采用内容。")
    identities = list(dict.fromkeys([*query.variables, *(query.sample_variables or [])]))
    supplied = {item.id: item for item in query.input_materials}
    if not set(identities) <= supplied.keys():
        raise ConflictError("探索附件缺少所选工作材料。")
    copies = execution_materials(
        object_session(record), record, identities, [supplied[identity] for identity in identities]
    )
    materials = {item["id"]: item for item in payload["materials"]}
    materials.update({item["id"]: item for item in copies})
    trial = payload.get("trial")
    if trial:
        trial = {
            **trial,
            "variables": [item for item in trial["variables"] if item["id"] not in supplied],
        }
    return {**payload, "materials": list(materials.values()), "trial": trial}


def exploration_column_query(payload, query, *, record):
    from grammosaic.research.material_description import material_query
    from grammosaic.research.measurement_interpretations import material_in

    payload = reference_material_payload(payload, query, record=record)
    identities = list(dict.fromkeys([*query.variables, *(query.sample_variables or [])]))
    return material_query(query, [material_in(payload, key) for key in identities])


def exploration_reference_materials(payload, query, *, record=None):
    """Stable read identities for the exact referenced material contents."""
    import hashlib
    import json

    from grammosaic.research.materials import normalized_content
    from grammosaic.research.objects import ResearchExplorationQuery

    payload = reference_material_payload(payload, query, record=record)
    items = {item["id"]: item for item in payload["materials"]}
    if payload["trial"] is not None:
        items.update({item["id"]: item for item in payload["trial"]["variables"]})
    identities = list(dict.fromkeys([*query.variables, *(query.sample_variables or [])]))
    if not set(identities) <= items.keys():
        raise ConflictError("探索附件材料已改变，请重新发送。")
    materials = {}
    for identity in identities:
        content = normalized_content(
            {
                key: items[identity][key]
                for key in ("measurement", "name", "scope", "adoption", "included_codes")
                if key in items[identity]
            }
        )
        reading = material_reading_reference(payload, identity, record=record)
        # Keep distinct material columns even when their scientific content agrees.
        # Display names do not change identity; the snapshot preserves their text.
        digest = hashlib.sha256(
            json.dumps(
                {
                    "column_id": identity,
                    "measurement": content["measurement"],
                    "scope": content["scope"],
                    "adoption": content.get("adoption"),
                    "included_codes": content.get("included_codes"),
                    "reading": reading,
                },
                sort_keys=True,
                ensure_ascii=False,
            ).encode()
        ).hexdigest()
        materials[identity] = {"id": "material:" + digest, **content}
    read_query = ResearchExplorationQuery(
        variables=[materials[identity]["id"] for identity in query.variables],
        society_collection_id=query.society_collection_id,
        matching_language_source=query.matching_language_source,
        sample_variables=[materials[identity]["id"] for identity in query.sample_variables]
        if query.sample_variables is not None
        else None,
        offset=query.offset,
        limit=query.limit,
    )
    return read_query, list(materials.values())


def exploration_reference_readings(payload, query, materials, *, record=None):
    """Exact adopted references keyed by their retained material identity."""
    payload = reference_material_payload(payload, query, record=record)
    identities = list(dict.fromkeys([*query.variables, *(query.sample_variables or [])]))
    return {
        material["id"]: reading
        for identity, material in zip(identities, materials, strict=True)
        if (reading := material_reading_reference(payload, identity, record=record)) is not None
    }


def register_reference_materials(record, frozen):
    """Retain readable message material content without changing shelf membership."""
    materials = {item["id"]: item for item in record.payload["materials"]}
    for item in frozen:
        # Discussing a local name must not rename an existing shared material.
        materials.setdefault(item["id"], item)
    if len(materials) != len(record.payload["materials"]):
        record.payload = {**record.payload, "materials": list(materials.values())}


def register_discussion_references(record, references):
    """Check frozen mutable objects and retain message materials in the send transaction."""
    from grammosaic.research.objects import Material, ResearchExplorationQuery

    retained = []
    retained_readings = {}
    for reference in references:
        if reference["kind"] == "material":
            identity = reference["request"]["material_id"]
            current = next(
                (item for item in record.payload["materials"] if item["id"] == identity), None
            )
            if (
                current is None
                or Material.model_validate(current).model_dump(mode="json") != reference["value"]
                or material_reading_reference(record.payload, identity, record=record)
                != reference["measurement_reading"]
            ):
                raise ConflictError("材料附件采用内容已变化，请重新发送。")
            # The message already carries this material's immutable adoption.
            # Referencing it does not publish another current research material.
            continue
        if reference["kind"] == "trial":
            trial = reference["value"]
            frozen, readings = [], {}
            if trial["variables"]:
                request = ResearchExplorationQuery(
                    variables=[item["id"] for item in trial["variables"]]
                )
                payload = {**record.payload, "trial": trial}
                _, frozen = exploration_reference_materials(payload, request, record=record)
                readings = exploration_reference_readings(payload, request, frozen, record=record)
            if frozen != reference["materials"] or readings != reference.get(
                "measurement_readings", {}
            ):
                raise ConflictError("试验附件采用解释在发送时已变化，请重新发送。")
            retained.extend(frozen)
            retained_readings.update(readings)
            continue
        if reference["kind"] == "plan":
            current = next(
                (
                    plan
                    for plan in record.payload["plans"]
                    if plan["id"] == reference["value"]["id"]
                ),
                None,
            )
            if current != reference["value"]:
                raise ConflictError("附件方案在发送时已变化，请重新发送。")
        if reference["kind"] != "exploration":
            continue
        request = ResearchExplorationQuery.model_validate(reference["request"]["query"])
        read_query, frozen = exploration_reference_materials(record.payload, request, record=record)
        readings = exploration_reference_readings(record.payload, request, frozen, record=record)
        if (
            readings != reference.get("measurement_readings", {})
            or read_query.model_dump(mode="json") != reference["read_query"]
            or exploration_column_query(record.payload, request, record=record).model_dump(
                mode="json"
            )
            != reference["value"]
        ):
            raise ConflictError("探索附件材料在发送时已变化，请重新发送。")
        retained.extend(frozen)
        retained_readings.update(readings)
    register_reference_materials(record, retained)
    if retained_readings:
        from sqlalchemy.orm import object_session

        from grammosaic.data.measurements.models import Adoption, ContentReference
        from grammosaic.research.measurement_interpretations import store_for

        store = store_for(object_session(record))
        items = {item["id"]: item for item in retained}
        registered = {item["id"]: item for item in record.payload["materials"]}
        for identity, reading in retained_readings.items():
            source = items[identity].get("adoption")
            if source is not None:
                adoption = store.adoption_content(
                    record.id, ContentReference.model_validate(source)
                )
                adoption = adoption.model_copy(
                    update={
                        "material_id": identity,
                        "scope": items[identity]["scope"],
                        "included_codes": items[identity].get("included_codes"),
                    }
                )
            else:
                adoption = Adoption(
                    research_id=record.id,
                    material_id=identity,
                    measurement=reading["measurement"],
                    interpretations=reading["interpretations"],
                    scope=items[identity]["scope"],
                    included_codes=items[identity].get("included_codes"),
                    reason="Exact adopted reading retained with exploration discussion",
                )
            reference = store.adopt(adoption)
            # The snapshot keeps its original source reference; its registered
            # material owns an equivalent adoption under the retained identity.
            registered[identity] = {
                **registered[identity],
                "adoption": reference.model_dump(mode="json"),
            }
        record.payload = {
            **record.payload,
            "materials": list(registered.values()),
            "measurement_readings": {
                **record.payload.get("measurement_readings", {}),
                **retained_readings,
            },
        }


def selected_sample_sites(sites, object_keys):
    """Selected societies specify links; a language alone includes its links."""
    selected = set(object_keys)
    specific_languages = {
        site.language_key
        for site in sites
        if site.society_key is not None and site.society_key in selected
    }
    return [
        site
        for site in sites
        if (site.society_key is not None and site.society_key in selected)
        or (site.language_key not in specific_languages and selected.intersection(site.object_keys))
    ]


def missing_pattern_members(data, request, *, diagnose=False):
    from grammosaic.data.exploration.missing_diagnosis import diagnose_missing_pattern
    from grammosaic.data.exploration.types import DescriptiveMissingPattern

    if request.coverage is not None or request.missing_pattern is None:
        raise ConflictError("当前资料中无法定位这一缺失组合。")
    if request.missing_pattern:
        pattern = next(
            (p for p in data.descriptive.missing_patterns if p.reasons == request.missing_pattern),
            None,
        )
        if pattern is None:
            raise ConflictError("当前资料中无法定位这一缺失组合。")
        sites = [site for site in data.descriptive.sample_sites if site.reasons == pattern.reasons]
    else:
        sites = [site for site in data.descriptive.sample_sites if site.common_usable is True]
        pattern = DescriptiveMissingPattern(reasons={}, units=data.descriptive.common_units)
    keys = {key for site in sites for key in site.object_keys}
    if request.object_keys is not None and set(request.object_keys) != keys:
        raise ConflictError("所选对象与缺失组合不一致，请重新选择。")
    diagnosis = None
    if diagnose:
        diagnosis = diagnose_missing_pattern(data, request.missing_pattern, sites=sites)
    return dict(
        missing_pattern=pattern,
        missing_diagnosis=diagnosis,
        read_assets_id=data.read_assets_id,
        object_keys=sorted(keys),
        variables=data.variables,
        observations=[o for o in data.observations if o.object_key in keys],
        sample_sites=sites,
    )


def coverage_members(data, request):
    """Resolve one original coverage cell without expanding its exact connections."""
    selection = request.coverage
    dimension = next(
        (d for d in data.descriptive.grouped_coverage if d.dimension == selection.dimension), None
    )
    row = (
        next((r for r in dimension.rows if r.key == selection.group_key), None)
        if dimension
        else None
    )
    matches = (
        [
            cell
            for cell in row.cells
            if (
                cell.column_id == selection.column_id
                and (selection.variable_id is None or cell.variable_id == selection.variable_id)
                if selection.column_id is not None
                else cell.variable_id == selection.variable_id
            )
        ]
        if row
        else []
    )
    if len(matches) != 1:
        raise ConflictError("请选择原覆盖图中的具体材料列，不能仅用测量区分多种读法。")
    cell = matches[0]
    selection = selection.model_copy(
        update={
            "column_id": cell.column_id,
            "variable_id": cell.variable_id,
        }
    )
    if selection.status == "candidate":
        indices, count = row.candidate_site_indices, row.candidate_count
    elif selection.status == "not_common":
        indices = sorted(set(cell.unavailable_site_indices + cell.unresolved_site_indices
                             + cell.excluded_by_selection_site_indices))
        count = cell.unavailable_count + cell.unresolved_count + cell.excluded_by_selection_count
    else:
        indices = getattr(cell, selection.status + "_site_indices")
        count = getattr(cell, selection.status + "_count")
    sites = [data.descriptive.sample_sites[i] for i in indices]
    keys = list(dict.fromkeys(k for site in sites for k in site.object_keys))
    if request.object_keys is not None and set(request.object_keys) != set(keys):
        raise ConflictError("所选原对象与原覆盖格不一致。")
    return dict(
        coverage=dict(selection=selection, group_label=row.label, unit=dimension.unit, count=count),
        read_assets_id=data.read_assets_id,
        object_keys=keys,
        variables=data.variables,
        observations=[o for o in data.observations if o.object_key in set(keys)],
        sample_sites=sites,
    )


def freeze_reference(researches, owner, research_id, request):
    """Capture message semantics once; browser state never supplies its referent."""
    from grammosaic.app.research.discussion_contracts import (
        ExplorationSelection,
        ExplorationSnapshot,
        InputSnapshot,
        PlanSnapshot,
        VariableSnapshot,
    )

    if request.kind == "common_sample":
        from grammosaic.app.research.discussion_contracts import CommonSampleSnapshot
        from grammosaic.research.common_samples import read_sample_location

        value = read_sample_location(researches, owner, research_id, request.sample_ref, request.sample_reading)
        return CommonSampleSnapshot(request=request, value=value).model_dump(mode="json")

    if request.kind == "activity":
        from grammosaic.app.research.discussion_contracts import (
            ActivityDiscussion,
            ActivitySnapshot,
        )
        from grammosaic.research import activities
        from grammosaic.research.history_reading import read_message

        with researches.database.session() as session:
            record = researches.owned(session, owner, research_id)
            value = (
                activities.Activity.model_validate(
                    activities._activity(session, research_id, request.activity_id).payload
                )
                if request.activity_id is not None
                else None
            )
            overview = activities._overview(session, record, limit=None)
            selected = next((item for item in overview.sources if item.ref == request.source), None)
            if request.source is not None and selected is None:
                from grammosaic.errors import NotFoundError

                raise NotFoundError("原研究内容不存在。")
            record_ids = [
                item.ref.id
                for item in overview.sources
                if item.ref.kind == "record" and request.activity_id in item.activity_ids
            ]
        message = None
        original_references = []
        if request.source is not None and request.source.kind == "message":
            original = read_message(researches, owner, research_id, request.source.id)
            # Original attachments remain saved at the exact historical event.
            # Carry their identities/selection, not another copy of large scientific bodies.
            data = original.get("data", {})
            references = data.get("references", [])
            for index, reference in enumerate(references):
                original_references.append(
                    {
                        "index": index,
                        "kind": reference.get("kind"),
                        "request": reference.get("request", reference),
                        "read": {
                            "tool": "workspace.activity.source",
                            "arguments": {
                                "kind": "message",
                                "id": request.source.id,
                            },
                        },
                    }
                )
            message = {
                key: original.get(key)
                for key in ("event_id", "task_id", "generation", "kind", "at")
            }
            message["data"] = {
                key: data[key]
                for key in ("source", "role", "text", "trial_focus", "evidence")
                if key in data
            }
        return ActivitySnapshot(
            request=request,
            value=ActivityDiscussion(
                activity=value,
                record_ids=record_ids,
                source_ref=request.source,
                source_title=selected.title if selected is not None else None,
                original_message=message,
                original_references=original_references,
            ),
        ).model_dump(mode="json")

    if request.kind == "research_path":
        from grammosaic.app.research.discussion_contracts import ResearchPathSnapshot
        from grammosaic.research.path import read_selection

        value = read_selection(
            researches, owner, research_id, node_id=request.node_id, edge_id=request.edge_id
        )
        return ResearchPathSnapshot(request=request, value=value).model_dump(mode="json")

    if request.kind == "visualization":
        from grammosaic.app.research.discussion_contracts import VisualizationSnapshot
        from grammosaic.research.visualizations import (
            read,
            sample_overview,
            summary,
            validate_selected_objects,
        )

        value = read(researches, owner, research_id, request.visualization_id)
        observed = request.observation_material_id
        if observed is not None and observed != "__common__" and observed not in value.material_ids:
            raise ConflictError("所观察的材料不属于原领域视图。")
        reading_value = (
            value
            if observed is None
            else value.model_copy(
                update={"color_variable_id": None if observed == "__common__" else observed}
            )
        )
        members = None
        if request.missing_pattern is not None:
            members = ExplorationSelection(**missing_pattern_members(value.data, request, diagnose=True))
        elif request.coverage is not None:
            members = ExplorationSelection(**coverage_members(value.data, request))
        elif request.object_keys is not None:
            selected = set(request.object_keys)
            validate_selected_objects(value.data, request.object_keys)
            members = ExplorationSelection(
                read_assets_id=value.data.read_assets_id,
                object_keys=request.object_keys,
                variables=value.data.variables,
                observations=[row for row in value.data.observations if row.object_key in selected],
                sample_sites=selected_sample_sites(value.data.descriptive.sample_sites, selected),
            )
        return VisualizationSnapshot(
            request=request,
            value=summary(reading_value),
            materials=value.materials,
            sample=sample_overview(value),
            members=members,
        ).model_dump(mode="json")
    if request.kind == "code":
        from grammosaic.app.research.discussion_contracts import CodeSnapshot, SelectedCodeRun
        from grammosaic.research.code import read_artifact, read_run, read_table_selection

        value = read_run(researches, owner, research_id, request.run_id)
        selection = None
        visual_selection = None
        if request.artifact_name is not None:
            if request.selection_ids is None:
                path, _ = read_artifact(
                    researches, owner, research_id, request.run_id, request.artifact_name
                )
                if request.row_indices is not None:
                    selection = read_table_selection(path, request.row_indices)
            if request.selection_ids is not None:
                from grammosaic.research.code_views import read_visual_selection

                visual_selection = read_visual_selection(
                    researches,
                    owner,
                    research_id,
                    request.run_id,
                    request.artifact_name,
                    request.selection_ids,
                )
        if selection is not None or visual_selection is not None:
            value = SelectedCodeRun(
                id=value.id, title=value.title, status=value.status,
                artifacts=[a.model_dump(mode="json", include={"name", "media_type", "size", "sha256"})
                           for a in value.artifacts if a.name == request.artifact_name],
            )
        return CodeSnapshot(
            request=request, value=value, selection=selection, visual_selection=visual_selection
        ).model_dump(mode="json")
    if request.kind == "report":
        from grammosaic.app.reports import read_report_preview
        from grammosaic.app.research.discussion_contracts import ReportSnapshot

        return ReportSnapshot(
            request=request,
            value=read_report_preview(
                researches,
                owner,
                research_id,
                request.report_id,
                discussion=True,
                include_html=False,
            ),
        ).model_dump(mode="json")
    if request.kind == "transform":
        from grammosaic.app.research.discussion_contracts import TransformSnapshot
        from grammosaic.research.transforms import compare

        value = compare(researches, owner, research_id, request.variable_id)
        if request.input_variable_id is not None and request.input_variable_id not in {
            variable.variable_id for variable in value.variables[:-1]
        }:
            raise ConflictError("所选输入测量不属于原加工产物。")
        selected = set(request.object_keys or [])
        if selected - {row.object_key for row in value.rows}:
            raise ConflictError("所选原对象不属于原加工产物。")
        return TransformSnapshot(
            request=request,
            value=value.model_copy(
                update={
                    "rows": [row for row in value.rows if row.object_key in selected],
                }
            ),
            rows_scope="selection" if request.object_keys is not None else "none",
            total_objects=len(value.rows),
        ).model_dump(mode="json")
    if request.kind == "reduction":
        from grammosaic.app.research.discussion_contracts import ReductionSnapshot

        value = researches.reduction(owner, research_id, request.calculation_id)
        if request.component_index is not None and request.component_index not in {
            component.index for component in value.components
        }:
            raise ConflictError("所选轴不属于原降维计算。")
        return ReductionSnapshot(request=request, value=value).model_dump(mode="json")
    if request.kind == "comparison":
        from grammosaic.app.relationships.comparison import ModelComparisonRequest
        from grammosaic.app.research.discussion_contracts import ComparisonSnapshot

        command = ModelComparisonRequest(left=request.left, right=request.right)
        comparison = researches.relationships.comparison(owner, research_id, command)
        originals = {
            side: researches.relationships.result(
                owner,
                research_id,
                reference.result_id,
                reference.input_id,
                reference.content_result_id,
            )
            for side, reference in (("left", request.left), ("right", request.right))
        }
        return ComparisonSnapshot(
            request=request, value=comparison["value"], **originals
        ).model_dump(mode="json")
    if request.kind == "literature":
        from grammosaic.app.research.discussion_contracts import LiteratureSnapshot
        from grammosaic.research.objects import AddLiterature

        from grammosaic.research.bibliography import selected_work

        reading = researches.read_literature(
            owner, research_id,
            AddLiterature(work_id=request.work_id, release=request.release, source_ref=request.source_ref),
        )
        works = researches.get(owner, research_id).get("literature", [])
        selected = next(iter(reading.get("readings", [])), {})
        if matched := selected_work(works, reading.get("source_ref"), source=selected,
                                    location=selected.get("location")):
            reading = matched[0]
        elif request.work_id:
            reading = next((work for work in works if work["work_id"] == request.work_id
                            and work.get("release") == request.release), reading)
        return LiteratureSnapshot(request=request, value=reading).model_dump(mode="json")
    if request.kind == "input":
        return InputSnapshot(
            request=request,
            value=researches.relationships.input(
                owner, research_id, request.input_job_id, request.input_id
            ),
        ).model_dump(mode="json")
    if request.kind == "material":
        from grammosaic.app.research.discussion_contracts import MaterialSnapshot

        with researches.database.session() as session:
            record = researches.owned(session, owner, research_id)
            material = next(
                (item for item in record.payload["materials"] if item["id"] == request.material_id),
                None,
            )
            if material is None:
                raise ConflictError("材料不属于本研究")
            reading = material_reading_reference(record.payload, material["id"], record=record)
            if reading is None:
                raise ConflictError("材料尚未保存测量采用，请重新取用材料。")
        return MaterialSnapshot(
            request=request, value=material, measurement_reading=reading
        ).model_dump(mode="json")
    if request.kind == "trial":
        from grammosaic.app.research.discussion_contracts import TrialSnapshot
        from grammosaic.research.objects import ResearchExplorationQuery

        with researches.database.session() as session:
            record = researches.owned(session, owner, research_id)
            draft = request.draft.model_copy(deep=True)
            researches.require_adopted_variables(
                record, [item.measurement.id for item in draft.variables]
            )
            current = record.payload["trial"]
            researches.normalize_material_scopes(
                draft.variables,
                [*record.payload["materials"], *(current["variables"] if current else [])],
            )
            registry = {item["id"]: item for item in record.payload["materials"]}
            for item in draft.variables:
                if item.adoption is not None:
                    material_reading_reference(
                        {**record.payload, "trial": draft.model_dump(mode="json")},
                        item.id,
                        record=record,
                    )
                elif item.source_material_id is not None:
                    source = registry.get(item.source_material_id)
                    if source is None or source["measurement"] != item.measurement.model_dump():
                        raise ConflictError("试验材料来源不属于当前研究或测量已改变")
            researches.validate_measurements(
                record,
                [
                    item.measurement.model_dump()
                    for item in draft.variables
                    if item.adoption is None
                ],
            )
            trial = draft.model_dump(mode="json")
            materials, measurement_readings = [], {}
            if trial["variables"]:
                all_query = ResearchExplorationQuery(
                    variables=[item["id"] for item in trial["variables"]]
                )
                trial_payload = {**record.payload, "trial": trial}
                _, materials = exploration_reference_materials(
                    trial_payload, all_query, record=record
                )
                measurement_readings = exploration_reference_readings(
                    trial_payload, all_query, materials, record=record
                )
            focus = trial["focus"]
            read_query = None
            if focus["variable_ids"]:
                read_query, _ = exploration_reference_materials(
                    {**record.payload, "trial": trial},
                    ResearchExplorationQuery(
                        variables=focus["variable_ids"],
                        sample_variables=focus["sample_variables"],
                    ),
                    record=record,
                )
            return TrialSnapshot(
                request=request,
                value=trial,
                materials=materials,
                read_query=read_query,
                measurement_readings=measurement_readings,
            ).model_dump(mode="json")
    if request.kind == "variable":
        with researches.database.session() as session:
            record = researches.owned(session, owner, research_id)
            researches.validate_measurements(record, [request.measurement.model_dump(mode="json")])
        return VariableSnapshot(request=request, value=request.measurement).model_dump(mode="json")
    if request.kind == "plan":
        value = researches.plan(owner, research_id, request.plan_id)
        analysis_plan = (
            researches.relationships.plan(owner, research_id, value["analysis_plan_id"])
            if value.get("analysis_plan_id")
            else None
        )
        return PlanSnapshot(request=request, value=value, analysis_plan=analysis_plan).model_dump(
            mode="json"
        )
    if request.kind == "exploration":
        with researches.database.session() as session:
            record = researches.owned(session, owner, research_id)
            resolved_query = exploration_column_query(record.payload, request.query, record=record)
            read_query, frozen_materials = exploration_reference_materials(
                record.payload, request.query, record=record
            )
            measurement_readings = exploration_reference_readings(
                record.payload, request.query, frozen_materials, record=record
            )
            if request.reading is not None:
                reading = request.reading
                payload = reference_material_payload(record.payload, request.query, record=record)
                from grammosaic.research.measurement_interpretations import material_in

                columns = {
                    key: material_in(payload, key)["measurement"]["id"]
                    for key in request.query.variables
                }
                if reading.column_id is not None:
                    if reading.column_id not in columns or (
                        reading.variable_id is not None
                        and columns[reading.column_id] != reading.variable_id
                    ):
                        raise ConflictError("描述读法中的材料列不属于原探索查询。")
                    reading = reading.model_copy(update={"variable_id": columns[reading.column_id]})
                elif reading.variable_id is not None:
                    matches = [
                        key for key, value in columns.items() if value == reading.variable_id
                    ]
                    if len(matches) != 1:
                        raise ConflictError(
                            "描述读法需要查询中的具体材料列，不能仅用测量区分多种读法。"
                        )
                    reading = reading.model_copy(update={"column_id": matches[0]})
                request = request.model_copy(update={"reading": reading})
        members = None
        if (
            request.object_keys is not None
            or request.coverage is not None
            or request.missing_pattern is not None
        ):
            query = request.query.model_copy(
                update={
                    "variables": list(
                        dict.fromkeys(
                            [
                                *request.query.variables,
                                *(request.query.sample_variables or []),
                            ]
                        )
                    ),
                }
            )
            original = researches.read_exploration(owner, research_id, query, full_population=True)
            selected = set(request.object_keys or [])
            if request.missing_pattern is None and selected - {row.object_key for row in original.observations}:
                raise ConflictError("所选原对象不属于原探索查询范围。")
            from grammosaic.research.visualizations import joint_sample_summary

            if request.missing_pattern is not None:
                members = ExplorationSelection(
                    **missing_pattern_members(original, request, diagnose=True),
                    sample=joint_sample_summary(original.descriptive),
                )
            elif request.coverage is not None:
                members = ExplorationSelection(
                    **coverage_members(original, request),
                    sample=joint_sample_summary(original.descriptive),
                )
            else:
                members = ExplorationSelection(
                    read_assets_id=original.read_assets_id,
                    object_keys=request.object_keys,
                    variables=original.variables,
                    observations=[
                        row for row in original.observations if row.object_key in selected
                    ],
                    sample=joint_sample_summary(original.descriptive),
                    sample_sites=selected_sample_sites(original.descriptive.sample_sites, selected),
                )
        return ExplorationSnapshot(
            materials=frozen_materials,
            request=request,
            value=resolved_query,
            members=members,
            read_query=read_query,
            measurement_readings=measurement_readings,
            column_bindings={
                identity: material["id"]
                for identity, material in zip(
                    dict.fromkeys(
                        [*request.query.variables, *(request.query.sample_variables or [])]
                    ),
                    frozen_materials,
                    strict=True,
                )
            },
        ).model_dump(mode="json")
    snapshot, _ = freeze_discussion(researches, owner, research_id, request, {})
    return snapshot


def freeze_plan_bindings(session, research_id, plans):
    """Retain numerical revisions for named workspace objects at the user boundary."""
    from grammosaic.app.relationships.contracts import PlanOut
    from grammosaic.app.storage import RelationshipPlanRow
    from grammosaic.errors import NotFoundError

    bindings = {}
    for plan in plans:
        if plan["analysis_plan_id"] is None:
            continue
        scientific = session.get(RelationshipPlanRow, plan["analysis_plan_id"])
        if scientific is None or scientific.research_id != research_id:
            raise NotFoundError("Workspace plan analysis not found")
        bindings[plan["id"]] = PlanOut.model_validate(scientific.payload).model_dump(mode="json")
    return bindings


def artifact_binding(artifact):
    """Read only the original saved reader's numerical identity, never a browser target."""
    if not artifact or artifact.get("status") != "ok":
        return {}
    data = artifact.get("data") or {}
    if not isinstance(data, dict):
        return {}
    if data.get("binding") is not None:
        return dict(data["binding"]) if isinstance(data["binding"], dict) else {}
    if artifact.get("tool") not in {"analysis.plan", "analysis.input", "analysis.support"}:
        return {}
    value = data.get("value") or {}
    if not isinstance(value, dict):
        return {}
    plan = value.get("plan")
    if not isinstance(plan, dict) or not plan:
        return {}
    job = value.get("job") or {}
    original_input = value.get("input_binding") or {}
    if not isinstance(job, dict) or not isinstance(original_input, dict):
        return {}
    specification = plan.get("specification")
    binding = {
        "analysis_contract": specification.get("version")
        if isinstance(specification, dict)
        else None,
        "analysis_plan": plan.get("id"),
        "analysis_revision": plan.get("revision"),
        "analysis_result": None,
        "analysis_content_result_id": None,
    }
    # Missing metadata remains visibly incomplete to memory applicability checks.
    # An absent saved input declaration cannot be treated as an explicit null pair.
    if job or "input_binding" in value:
        binding.update(
            analysis_input_job=job.get("id") or original_input.get("input_job_id"),
            analysis_input_id=job.get("input_id") or original_input.get("input_id"),
        )
    return binding
