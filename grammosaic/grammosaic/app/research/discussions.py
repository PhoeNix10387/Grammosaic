"""Freeze owned scientific values and their exact query without adopting visual filters."""

from grammosaic.errors import ConflictError


def material_reading_reference(payload, identity, *, record=None, selected=None):
    from grammosaic.research.measurement_interpretations import material_in, store_for

    # A draft and the live material can share an ID while retaining different readings.
    material = selected if selected is not None else material_in(payload, identity)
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
        reading = material_reading_reference(payload, identity, record=record, selected=content)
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
        pairing_from=query.pairing_from,
        member_list_ref=query.member_list_ref,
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
        if (
            reading := material_reading_reference(
                payload, identity, record=record, selected=material
            )
        ) is not None
    }


def register_reference_materials(record, frozen):
    """Retain readable message material content without changing shelf membership."""
    materials = {item["id"]: item for item in record.payload["materials"]}
    added = set()
    for item in frozen:
        if item["id"] not in materials:
            materials[item["id"]] = {**item, "reference_only": True}
            added.add(item["id"])
    if added:
        record.payload = {**record.payload, "materials": list(materials.values())}
    return added


def _referenced_material(record, request):
    from sqlalchemy.orm import object_session

    from grammosaic.data.measurements.models import ContentReference
    from grammosaic.research.measurement_interpretations import read_version, store_for

    identity = request["material_id"]
    material = next(
        (item for item in record.payload["materials"] if item["id"] == identity), None
    )
    if material is None:
        raise ConflictError("材料不属于本研究")
    if digest := request.get("adoption_digest"):
        return read_version(
            store_for(object_session(record)), record.id, material,
            ContentReference(id=identity, digest=digest),
        ).model_dump(mode="json")
    return material


def _matches_excerpt(text, excerpt):
    """Allow selection across inline markup, preserving visible word order."""
    if excerpt in text:
        return True
    from markdown_it import MarkdownIt

    blocks = []
    for token in MarkdownIt().enable("table").parse(text):
        if token.type == "inline":
            blocks.append("".join(
                " " if part.type in {"softbreak", "hardbreak"} else part.content
                for part in token.children if part.type != "html_inline"
            ))
        elif token.type in {"fence", "code_block"}:
            blocks.append(token.content)
    return " ".join(excerpt.split()) in " ".join(" ".join(blocks).split())


def register_discussion_references(record, references):
    """Check frozen mutable objects and retain message materials in the send transaction."""
    from grammosaic.app.research.discussion_contracts import is_quotation
    from grammosaic.research.objects import Material, ResearchExplorationQuery

    quoted = {
        ref["value"]["original_message"]["event_id"] for ref in references if is_quotation(ref)
    }
    if quoted:
        # Replacement may retire a source between preview and the write transaction.
        from sqlalchemy import select
        from sqlalchemy.orm import object_session

        from grammosaic.app.storage import EventRow, TaskRow
        from grammosaic.research.history_reading import visible_discussion

        visible = object_session(record).scalars(
            select(EventRow.id).join(TaskRow).where(
                TaskRow.research_id == record.id, EventRow.id.in_(quoted), *visible_discussion()
            )
        )
        if set(visible) != quoted:
            raise ConflictError("引用的原消息已被撤回，请重新选择。")
    retained = []
    retained_readings = {}
    for reference in references:
        if reference["kind"] == "material":
            identity = reference["request"]["material_id"]
            current = _referenced_material(record, reference["request"])
            if (
                Material.model_validate(current).model_dump(mode="json") != reference["value"]
                or material_reading_reference(
                    record.payload, identity, record=record, selected=current
                )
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
    added = register_reference_materials(record, retained)
    # Replaying an attachment must preserve later edits to a promoted material.
    retained_readings = {k: v for k, v in retained_readings.items() if k in added}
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


def selected_sample_sites(sites, object_keys, indices=None):
    from grammosaic.data.exploration.selected_sites import positions_for

    positions = positions_for([site.model_dump() for site in sites], object_keys, indices)
    return [site for i, site in enumerate(sites) if i in positions]


def _selection_matrix(pair, points, distributions=None):
    """Use the same weighted table and category order as the displayed comparison."""
    from research_methods.descriptive import WeightedContingency

    from grammosaic.app.research.discussion_contracts import SelectionMatrix

    row, column = pair.column_ids or pair.variables
    table = WeightedContingency(
        (str(p.values[row]), str(p.values[column]), p.weight) for p in points
    )
    return SelectionMatrix(
        column_ids=[row, column],
        total_weight=table.total,
        row_totals=table.row_totals,
        column_totals=table.column_totals,
        cells=pair.cells if distributions is None else table.table(
            [c.code for c in distributions[0].categories],
            [c.code for c in distributions[1].categories],
        ),
    )


def selection_statistics(data, request, members):
    """Compare the exact captured positions, including unusable candidates on both sides."""
    from grammosaic.app.research.discussion_contracts import SelectionScope, SelectionStatistics
    from grammosaic.data.exploration.descriptive import original_distributions
    from grammosaic.data.exploration.selected_sites import split_objects

    summary = data.descriptive
    sites = summary.sample_sites
    # The resolvers above and below take rows directly from this exact list.
    # Identity distinguishes repeated links even when displayed values agree.
    selected = {id(site) for site in members.sample_sites}
    positions = {i for i, site in enumerate(sites) if id(site) in selected}
    if len(positions) != len(members.sample_sites):
        raise ConflictError("选中的位置不属于这份原表，请重新选择。")
    left, right = split_objects(
        [site.model_dump() for site in sites], positions, data.observations, members.object_keys
    )
    displayed = (
        request.query.variables if request.kind == "exploration"
        else [v.column_id for v in summary.variables]
    )

    pair = summary.pair if request.matrix_base else None
    full_matrix = None
    if request.matrix_base:
        if (
            not pair or pair.kind != "category_category"
            or (pair.column_ids or pair.variables) != displayed
        ):
            raise ConflictError("当前材料不对应这份分类交叉表，请重新打开原表。")
        # Point order is the usable subsequence of the frozen sites (as in project_sample).
        usable = [i for i, site in enumerate(sites) if site.common_usable is True]
        if len(usable) != len(pair.points):
            raise ConflictError("交叉表与原样本的可用记录不一致，请重新打开原表。")
        full_matrix = _selection_matrix(pair, pair.points)

    def scope(keys, indices):
        singles, _ = original_distributions(
            data.variables, (r for r in data.observations if r.object_key in keys), displayed
        )
        matrix = None
        if pair:
            points = (p for i, p in zip(usable, pair.points, strict=True) if i in indices)
            matrix = _selection_matrix(pair, points, singles)
        return SelectionScope(
            matrix=matrix,
            candidate_units=len(indices),
            common_units=sum(sites[i].common_usable is True for i in indices),
            variables=singles,
        )

    return SelectionStatistics(
        full=SelectionScope(
            matrix=full_matrix,
            candidate_units=summary.candidate_units,
            common_units=summary.common_units,
            variables=[v for v in summary.variables if v.column_id in displayed],
        ),
        selected=scope(left, positions),
        remainder=scope(right, set(range(len(sites))) - positions)
        if request.selection_mode == "compare" else None,
        shared_objects=len(left & right),
    )


def capture_members(data, request, *, sample=None):
    from grammosaic.app.research.discussion_contracts import ExplorationSelection

    if request.kind == "exploration":
        if request.site_indices is not None and not request.common_sample_ref:
            raise ConflictError("配对位置需要原样本版本，请重新打开原表。")
        if request.common_sample_ref and request.common_sample_ref != data.descriptive.sample_ref:
            raise ConflictError("材料或配对已有变化，请回到原版本或在新表中重新选择。")
    if request.missing_pattern is not None:
        fields = missing_pattern_members(data, request, diagnose=True)
    elif request.coverage is not None:
        fields = coverage_members(data, request)
    else:
        selected = set(request.object_keys)
        fields = dict(
            read_assets_id=data.read_assets_id,
            object_keys=request.object_keys,
            variables=data.variables,
            observations=[row for row in data.observations if row.object_key in selected],
            sample_sites=selected_sample_sites(
                data.descriptive.sample_sites, selected, request.site_indices
            ),
        )
    if request.site_indices is not None and (
        request.coverage or request.missing_pattern is not None
    ):
        exact = selected_sample_sites(
            data.descriptive.sample_sites, fields["object_keys"], request.site_indices
        )
        if exact != fields["sample_sites"]:
            raise ConflictError("所选位置与原分组不一致，请重新选择。")
    members = ExplorationSelection(**fields, sample=sample)
    if request.selection_mode or request.matrix_base:
        members.statistics = selection_statistics(data, request, members)
    return members


def missing_pattern_members(data, request, *, diagnose=False):
    from grammosaic.data.exploration.missing_diagnosis import (
        diagnose_missing_pattern,
        pattern_comparison,
    )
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
    comparison = None
    if scope := getattr(request, "missing_scope", None):
        sites, comparison = pattern_comparison(data, scope, sites)
        if not sites and pattern.units:
            raise ConflictError("所选分组没有这一组合的成员，请回到完整范围。")
    keys = {key for site in sites for key in site.object_keys}
    if request.object_keys is not None and set(request.object_keys) != keys:
        raise ConflictError("所选对象与缺失组合不一致，请重新选择。")
    diagnosis = None
    if diagnose:
        diagnosis = diagnose_missing_pattern(data, request.missing_pattern, sites=sites)
        if comparison:
            diagnosis["displayed_comparison"] = comparison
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
        ExplorationSnapshot,
        VariableSnapshot,
    )

    if request.kind in {"exploration", "visualization"} and (
        request.selection_mode or request.site_indices
    ) and not (request.object_keys or request.coverage or request.missing_pattern is not None):
        raise ConflictError("请在原表中选择要引用的记录。")

    if request.kind == "common_sample":
        from grammosaic.app.research.discussion_contracts import CommonSampleSnapshot
        from grammosaic.research.common_samples import read_sample_location

        value = read_sample_location(
            researches, owner, research_id, request.sample_ref, request.sample_reading
        )
        return CommonSampleSnapshot(request=request, value=value).model_dump(mode="json")

    if request.kind == "activity":
        from grammosaic.app.research.discussion_contracts import (
            ActivityDiscussion,
            ActivitySnapshot,
        )
        from grammosaic.errors import NotFoundError
        from grammosaic.research import activities
        from grammosaic.research.history_reading import _read_message

        original = None
        with researches.database.session() as session:
            record = researches.owned(session, owner, research_id)
            value = (
                activities.Activity.model_validate(
                    activities._activity(session, research_id, request.activity_id).payload
                )
                if request.activity_id is not None
                else None
            )
            if request.source is not None and request.source.kind == "message":
                identity = request.source.id
                # Match the directory's canonical SQLite event IDs exactly.
                if (
                    not identity.isascii() or not identity.isdecimal() or identity.startswith("0")
                    or len(identity) > 19 or int(identity) > 2**63 - 1
                ):
                    raise NotFoundError("原研究内容不存在。")
                original = _read_message(session, record, identity)
            if original and request.activity_id is None:
                # No activity membership or records accompany a standalone quotation.
                # The event reader already checks ownership, visibility and generation.
                record_ids = []
                title = (
                    "助手回复" if original["kind"] != "message"
                    else "后台接续" if original["data"]["source"] == "host_continuation"
                    else "用户消息"
                )
            else:
                overview = activities._overview(session, record, limit=None)
                selected = next(
                    (item for item in overview.sources if item.ref == request.source), None
                )
                if request.source is not None and selected is None:
                    raise NotFoundError("原研究内容不存在。")
                title = selected.title if selected is not None else None
                record_ids = [
                    item.ref.id
                    for item in overview.sources
                    if item.ref.kind == "record" and request.activity_id in item.activity_ids
                ]
        message = None
        original_references = []
        if original:
            # Original attachments remain saved at the exact historical event.
            # Carry their identities/selection, not another copy of large scientific bodies.
            data = original.get("data", {})
            if request.excerpt and not _matches_excerpt(data["text"], request.excerpt):
                raise ConflictError("所选摘录与原消息不符，请重新选择。")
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
                source_title=title,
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
        if request.object_keys is not None:
            validate_selected_objects(value.data, request.object_keys)
        if request.object_keys or request.missing_pattern is not None or request.coverage:
            members = capture_members(value.data, request)
        return VisualizationSnapshot(
            request=request,
            value=summary(reading_value),
            materials=value.materials,
            sample=sample_overview(value),
            members=members,
        ).model_dump(mode="json")
    if request.kind == "code":
        from grammosaic.app.research.discussion_contracts import CodeSnapshot, SelectedCodeRun
        from grammosaic.research.code import calculation_input, read_run, read_table_selection

        value = read_run(researches, owner, research_id, request.run_id)
        selection = None
        visual_selection = None
        if request.artifact_name is not None:
            if request.selection_ids is None:
                data, _ = calculation_input(
                    researches, owner, research_id, request.run_id, request.artifact_name
                )
                if request.row_indices is not None:
                    selection = read_table_selection(
                        request.artifact_name, request.row_indices, data=data
                    )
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
                visual_selection.verify_focus(request.member_focus)
        if selection is not None or visual_selection is not None:
            value = SelectedCodeRun(
                id=value.id,
                title=value.title,
                status=value.status,
                artifacts=[
                    a.model_dump(mode="json", include={"name", "media_type", "size", "sha256"})
                    for a in value.artifacts
                    if a.name == request.artifact_name
                ],
            )
        return CodeSnapshot(
            request=request, value=value, selection=selection, visual_selection=visual_selection
        ).model_dump(mode="json")
    if request.kind == "upload":
        from grammosaic.app.research.discussion_contracts import UploadedTableHeader, UploadSnapshot
        from grammosaic.data.sources.record_files import delimited_header, text_encoding
        from grammosaic.research.code_inputs import path_format
        from grammosaic.research.files import read_content, verified_original

        if request.sheet is None:
            item, original = verified_original(researches, owner, research_id, request.file_id)
        else:
            read = read_content(
                researches, owner, research_id, request.file_id, sheet=request.sheet, limit=1
            )
            if read.get("sheet") != request.sheet:
                raise ConflictError("所选工作表不在这份文件里，请重新选择。")
            item = read["file"]
        if item["sha256"] != request.sha256:
            raise ConflictError("这份文件与选择时的版本不符，请重新选择。")
        header = None
        if request.sheet is not None:
            header = UploadedTableHeader(format="xlsx", columns=read["columns"])
        else:
            fmt = path_format(item["filename"], item["media_type"])
            if request.row_indices:
                from grammosaic.research.files import selected_records

                selected = selected_records(original, fmt, request.row_indices, request.column)
                header = UploadedTableHeader(
                    format=fmt, columns=selected.columns, encoding=text_encoding(original)
                )
            elif fmt in {"csv", "tsv"} and item.get("readable"):
                header = UploadedTableHeader(
                    format=fmt,
                    columns=delimited_header(original, fmt),
                    encoding=text_encoding(original),
                )
        return UploadSnapshot(request=request, value=item, header=header).model_dump(mode="json")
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
    if request.kind == "literature":
        from grammosaic.app.research.discussion_contracts import LiteratureSnapshot
        from grammosaic.research.bibliography import selected_work
        from grammosaic.research.objects import AddLiterature

        reading = researches.read_literature(
            owner,
            research_id,
            AddLiterature(
                work_id=request.work_id, release=request.release, source_ref=request.source_ref
            ),
        )
        if request.identity:
            from grammosaic.research.publication import pinned_passage

            passage = pinned_passage(researches.config, request.model_dump())
            if chapter := passage["work"].get("chapter"):
                from grammosaic.research.bibliography import chapter_fields

                # Keep the address of the book while citing the author of the selected chapter.
                fields = chapter_fields(chapter, reading.get("year"))
                reading = {**reading, "authors": [], "doi": None, "url": chapter.get("url"),
                           **fields, "readings": []}
                return LiteratureSnapshot(request=request, value=reading).model_dump(mode="json")
        works = researches.get(owner, research_id).get("literature", [])
        selected = next(iter(reading.get("readings", [])), {})
        if matched := selected_work(works, reading.get("source_ref"), source=selected,
                                    location=selected.get("location")):
            reading = matched[0]
        elif request.work_id:
            reading = next((work for work in works if work["work_id"] == request.work_id
                            and work.get("release") == request.release), reading)
        return LiteratureSnapshot(request=request, value=reading).model_dump(mode="json")
    if request.kind == "material":
        from grammosaic.app.research.discussion_contracts import MaterialSnapshot

        with researches.database.session() as session:
            record = researches.owned(session, owner, research_id)
            material = _referenced_material(record, request.model_dump())
            reading = material_reading_reference(
                record.payload, material["id"], record=record, selected=material
            )
            if reading is None:
                raise ConflictError("材料尚未保存测量采用，请重新取用材料。")
        return MaterialSnapshot(
            request=request, value=material, measurement_reading=reading
        ).model_dump(mode="json")
    if request.kind == "trial":
        from grammosaic.app.research.discussion_contracts import TrialSnapshot
        from grammosaic.research.materials import check_material_selection
        from grammosaic.research.measurement_interpretations import store_for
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
                    working = item.model_dump(mode="json")
                    check_material_selection(store_for(session), research_id, working)
                    item.included_codes = working["included_codes"]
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
    if request.kind == "exploration":
        with researches.database.session() as session:
            record = researches.owned(session, owner, research_id)
            if request.query.input_materials:
                request = request.model_copy(deep=True)
                researches.normalize_material_scopes(request.query.input_materials, ())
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
            query = request.query
            all_columns = list(dict.fromkeys([*query.variables, *(query.sample_variables or [])]))
            if request.matrix_base and all_columns != query.variables:
                original = researches.read_exploration(
                    owner, research_id, query,
                    full_population=True, include_sample_observations=True,
                )
            else:
                query = query.model_copy(update={"variables": all_columns})
                original = researches.read_exploration(
                    owner, research_id, query, full_population=True
                )
            selected = set(request.object_keys or [])
            if request.missing_pattern is None and selected - {
                row.object_key for row in original.observations
            }:
                raise ConflictError("所选原对象不属于原探索查询范围。")
            from grammosaic.research.visualizations import joint_sample_summary

            members = capture_members(
                original, request, sample=joint_sample_summary(original.descriptive)
            )
            if request.common_sample_ref is None and original.descriptive.sample_ref:
                request = request.model_copy(
                    update={"common_sample_ref": original.descriptive.sample_ref}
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
    raise ValueError(f"Unknown research reference {request.kind}")
