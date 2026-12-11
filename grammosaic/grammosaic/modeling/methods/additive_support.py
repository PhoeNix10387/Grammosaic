"""Original frozen evidence -> shared complete support and design, without R or mesh files."""

from __future__ import annotations

from collections import Counter

from pydantic import TypeAdapter, ValidationError

from grammosaic.data.measurements.selection import selected_code
from grammosaic.data.samples.coordinates import valid_area_point
from grammosaic.data.samples.frozen_groups import group_options, unknown_groups, within_groups
from grammosaic.data.samples.frozen_review import pointer_part
from grammosaic.data.samples.frozen_review_types import PublicIssue
from grammosaic.data.samples.measurement_metadata import (
    category_metadata,
    category_pointer,
    declared_type,
    measurement_unit,
    numeric_measurement,
    source_database,
)
from grammosaic.data.samples.readable_utils import key
from grammosaic.data.sources.frozen import digest
from grammosaic.modeling.methods import additive_contracts as c
from grammosaic.modeling.methods.model_construction import (
    CandidateCell,
    CandidateRow,
    construct_preview,
)
from grammosaic.modeling.methods.relationship_sources import (
    SupportFailure,
    _codes,
)

_NOT_CHECKED = [
    "full_tree_and_classification_resource_bytes",
    "bm_basis",
    "spde_mesh_and_projection",
    "numerical_execution",
    "posterior_predictive",
    "prior_sensitivity",
    "interval_calibration",
    "measurement_applicability",
    "source_supported_interpretation",
    "researcher_use",
]

STAGES = ["bindings", "codebooks", "groups", "observations", "wide_rows", "common_design"]
CORE_FILES = (
    "grammosaic/modeling/methods/additive_contracts.py",
    "grammosaic/modeling/methods/additive_support.py",
    "grammosaic/modeling/methods/model_construction.py",
    "grammosaic/modeling/methods/sample_formation.py",
    "research_methods/models/binary/family_decomposition.py",
    "research_methods/models/binary/design.py",
    "research_methods/models/binary/schema.py",
    "grammosaic/modeling/methods/relationship_sources.py",
    "grammosaic/modeling/methods/relationship_types.py",
    "grammosaic/data/measurements/models.py",
    "grammosaic/data/samples/frozen_groups.py",
    "grammosaic/data/samples/adopted_context.py",
    "grammosaic/data/samples/analysis_wide.py",
    "grammosaic/data/samples/analysis_wide_reader.py",
    "grammosaic/data/samples/measurement_metadata.py",
    "grammosaic/data/measurements/semantics.py",
)


def method_identity():
    from .relationship_runtime import code_path

    return key(
        "relationship-support-core-v3", {name: digest(code_path(name)) for name in CORE_FILES}
    )


def resolved_terms(preview):
    result = []
    for info in preview.model_terms:
        info = dict(info)
        try:
            result.append(TypeAdapter(c.TermView).validate_python(info))
        except ValidationError:
            # An unresolved scale/order/category block is described by its public issue
            # and original specification, never as a complete display/numerical term.
            continue
    return result


def design_review(preview):
    if preview.design is None:
        return None
    return c.DesignReview.model_validate(
        {k: preview.design[k] for k in c.DesignReview.model_fields}
    )


def collect_support(reader, specification, *, common_pairs=None, allow_alternate_response=False):
    """The no-R review and numerical preparation call this exact original-fact core."""
    spec = c.parse_specification(specification)
    needs_social = spec.parameters.spatial is not None or any(
        v.description.object_kind == "society"
        for v in reader.source.variables
        if v.description.id in {t.variable_id for t in spec.terms}
    )
    needs_phylogeny = spec.parameters.phylogeny is not None
    needs_family = spec.family_heterogeneity is not None or spec.family_decomposition is not None
    reader.check()
    source, catalog = reader.source, reader.catalog
    completed, stage, scanned = [], "bindings", 0

    def fail(code, message, *, targets=(), partial=None):
        raise SupportFailure(
            code,
            message,
            stage=stage,
            completed=completed,
            scanned=scanned,
            total=len(source.rows),
            targets=targets,
            partial=partial,
        )

    if reader.binding().state != "verified":
        fail("preparation_binding_conflict", "原冻结准备／目录绑定尚未确认，需由宿主核对。")
    if source.version != "analysis-wide-preparation-v1":
        fail("preparation_version_unsupported", "需要当前有效Y单宽表准备。")
    if source.id != spec.source_preparation_id or (
        source.response_variable_id != spec.y_id and not allow_alternate_response
    ):
        fail("variable_binding_conflict", "规格的准备身份或语言响应变量与原冻结产物不同。")
    if needs_social and reader.binding().actual_society_collection_id != spec.society_collection_id:
        fail("society_collection_conflict", "规格社会集合与实际冻结集合不同；不能以请求意图覆盖。")
    selected = [
        spec.y_id,
        *[term.variable_id for term in sorted(spec.terms, key=lambda t: t.variable_id)],
    ]
    variables = {v.description.id: v for v in source.variables}
    if not set(selected) <= set(variables):
        fail("variable_binding_conflict", "有选择的变量不在原准备中。")
    completed.append(stage)
    stage = "codebooks"
    yvar = variables[spec.y_id]
    if yvar.description.object_kind != "language" or source_database(yvar) not in (
        "grambank",
        "wals",
    ):
        fail(
            "unsupported_y",
            "Y 必须是原 Grambank/WALS 语言变量。",
            targets=[{"variable_id": spec.y_id}],
        )

    def source_codes(variable):
        try:
            return _codes(variable)
        except ValueError:
            fail(
                "source_codebook_unavailable",
                "需要唯一原类别码及其源有效性说明。",
                targets=[{"variable_id": variable.description.id}],
            )

    frozen_adoptions = {a.measurement.id: a for a in reader.header.execution_input.materials}

    def selected_source_code(variable, code_id):
        raw = next(
            (
                category.code
                for category in variable.description.value_domain.categories
                if str(category.code) == code_id
            ),
            code_id,
        )
        return selected_code(raw, frozen_adoptions[variable.description.id].included_codes)

    ycodes = source_codes(yvar)
    substantive_y = {
        code["code_id"]
        for code in ycodes
        if code["semantic"] == "substantive" and selected_source_code(yvar, code["code_id"])
    }
    if len(substantive_y) != 2 or set(spec.y_codes) != substantive_y:
        fail(
            "unsupported_y",
            "Y 需恰好两类实质原码，并明确事件／对照。",
            targets=[{"variable_id": spec.y_id}],
        )
    for term in spec.terms:
        variable = variables[term.variable_id]
        measurement_path = f"/measurements/{pointer_part(term.variable_id)}"
        target = [{"variable_id": term.variable_id}]
        if variable.description.object_kind == "language" and source_database(
            variable
        ) != source_database(yvar):
            fail("unsupported_x", "语言 X 需要同一原对象来源或明确对象映射。", targets=target)
        if term.source != reader.location(measurement_path):
            fail("term_source_conflict", "模型项证据必须定位该原变量的完整说明。", targets=target)
        if term.source_declared_type != declared_type(variable.description):
            fail(
                "source_type_conflict",
                "保存的源声明类型与原数据不同；采用表示应另行说明。",
                targets=target,
            )
        if isinstance(term, c.IndexSpecificationTerm):
            codes = source_codes(variable)
            original = {
                code["code_id"]: code
                for code in codes
                if code["semantic"] == "substantive"
                and selected_source_code(variable, code["code_id"])
            }
            if set(original) != {level.code_id for level in term.levels}:
                fail(
                    "source_codebook_conflict",
                    "类别表示需完整保留本次纳入的实质原 Code_ID，不能造联合类别或静默并组。",
                    targets=target,
                )
            positions = {
                code["code_id"]: i
                for i, code in enumerate(
                    category_metadata(variable.description, variable.interpretations)
                )
            }
            for level in term.levels:
                if level.label != original[level.code_id][
                    "label"
                ] or level.source != reader.location(
                    f"{measurement_path}/"
                    f"{category_pointer(variable.description, positions[level.code_id])}"
                ):
                    fail(
                        "source_codebook_conflict", "类别标签／定位与原代码本不同。", targets=target
                    )
            if term.order_source is not None:
                try:
                    reader.read_location(term.order_source)
                except (ValueError, KeyError, IndexError):
                    fail(
                        "ordinal_order_evidence_unavailable",
                        "顺序依据无法在原冻结证据定位。",
                        targets=target,
                    )
        else:
            valid_continuous = numeric_measurement(variable.description, variable.interpretations)
            if not valid_continuous:
                fail(
                    "continuous_measurement_required",
                    "连续项需要源声明的数值测量，不将类别码当数量。",
                    targets=target,
                )
            native_unit = measurement_unit(variable.description)
            if native_unit is not None and native_unit != term.unit:
                fail(
                    "source_unit_conflict",
                    "声明单位与原测量单位不同；请先以明确的加工产物完成单位换算。",
                    targets=target,
                )
    completed.append(stage)
    stage = "groups"
    languages = {o.object_key: o for o in source.population.languages}
    societies = {o.object_key: o for o in source.population.societies}
    try:
        context = reader.catalog_contexts()
    except KeyError:
        fail("catalog_object_missing", "原端点不在绑定的完整目录中。")
    invalid = {
        name: keys
        for name, keys in unknown_groups(
            spec.scope, group_options(context, languages, societies)
        ).items()
        if keys
    }
    if invalid:
        fail("unknown_group", "组键不在原冻结目录，请重新选取合法组。")
    completed.append(stage)
    stage = "observations"
    assignment = {}
    for match in source.matching.societies:
        if match.society_object_key in assignment:
            fail("matching_assignment_conflict", "同一社会有重复冻结分配，需回查原配对。")
        assignment[match.society_object_key] = match.language_object_key
    completed.append(stage)
    stage = "wide_rows"
    candidates, wide_exclusions, expanded = [], Counter(), {}
    dispositions = []
    seen_languages = set()
    common_languages = (
        {language for language, _ in common_pairs}
        if common_pairs is not None and not needs_social
        else None
    )
    for ri, row in enumerate(source.rows):
        scanned = ri + 1
        lk, sk = row.get("language_object_key"), row.get("society_object_key")
        if lk is None or (needs_social and sk is None):
            wide_exclusions["unpaired_endpoint"] += 1
            dispositions.append(("unpaired_endpoint",))
            continue
        if lk not in languages or (
            needs_social and (sk not in societies or assignment.get(sk) != lk)
        ):
            fail(
                "wide_matching_conflict", "宽表端点与原冻结配对不符。", targets=[{"row_index": ri}]
            )
        if not needs_social:
            sk = None
            if lk in seen_languages:
                dispositions.append(("collapsed_to_language",))
                continue
        if common_pairs is not None and (
            (needs_social and (lk, sk) not in common_pairs)
            or (not needs_social and lk not in common_languages)
        ):
            wide_exclusions["outside_comparison_sample"] += 1
            dispositions.append(("outside_comparison_sample",))
            continue
        lo = context[lk]
        so = context[sk] if sk is not None else None
        if so and so["society_collection_id"] != spec.society_collection_id:
            fail(
                "society_collection_conflict",
                "原社会端点集合与规格不同。",
                targets=[{"row_index": ri}],
            )
        family = lo.get("classification", {}).get("language_classification_root_code")
        area = so["area"].get("area") if so else None
        if not within_groups(spec.scope, family, area, lo["glottocode"]):
            wide_exclusions["outside_group_scope"] += 1
            dispositions.append(("outside_group_scope",))
            continue
        dependence_exclusions = []
        if needs_phylogeny and not lo.get("phylogeny", {}).get("reference_id"):
            dependence_exclusions.append("missing_phylogeny")
        if needs_family and not family:
            dependence_exclusions.append("missing_family_classification")
        if spec.parameters.spatial is not None:
            point = so.get("analysis_point", {})
            if (
                point.get("state") != "valid"
                or valid_area_point(point.get("latitude"), point.get("longitude")) is None
            ):
                dependence_exclusions.append("missing_society_location")
        if dependence_exclusions:
            # Preserve the first-error tally; the frozen member keeps all component reasons.
            wide_exclusions[dependence_exclusions[0]] += 1
            dispositions.append(tuple(dependence_exclusions))
            continue
        seen_languages.add(lk)
        cells = {}
        for vid in selected:
            native = (
                languages[lk].object_id
                if variables[vid].description.object_kind == "language"
                else societies[sk].object_id
            )
            if native in reader.header.multiple_observations.get(vid, []):
                fail(
                    "multiple_original_observations",
                    "原单位有多个观察，不能自动选首条。",
                    targets=[{"variable_id": vid}, {"row_index": ri}],
                )
            status = "usable" if vid == source.response_variable_id else row[vid + "__status"]
            value = row[vid]
            continuous = vid != spec.y_id and isinstance(
                next(t for t in spec.terms if t.variable_id == vid),
                c.ContinuousSpecificationTerm,
            )
            cells[vid] = CandidateCell(
                status=status,
                value=value,
                code_id=None if continuous else value,
                numeric_value=float(value) if continuous and status == "usable" else None,
                source_semantic="substantive" if status == "usable" else status,
                original_code=None if continuous else value,
                observation=None
                if status == "no_observation"
                else reader.cell_location(vid, native),
            )
        pair = CandidateRow(
            language_object_key=lk,
            society_object_key=sk,
            cells=cells,
            wide_locations=[reader.location(f"/rows/{ri}")],
        )
        candidates.append(pair)
        dispositions.append(())
        identity = (lk, sk)
        retained = expanded.setdefault(identity, dict(wide_record_ids=[], correspondence_ids=[]))
        retained["wide_record_ids"].append(row["record_id"])
        if needs_social:
            retained["correspondence_ids"].extend(row.get("correspondence_ids", []))
    completed.append(stage)
    stage = "common_design"
    preview = construct_preview(
        spec.construction_request(),
        candidates,
        decomposition=spec.family_decomposition,
        family_roots={
            k: v["classification"].get("language_classification_root_code")
            for k, v in context.items()
            if "classification" in v
        },
    )
    reference_kinds = {row["reference_id"]: row["kind"] for row in catalog.header["references"]}
    contributions = []
    for contribution in preview.contributions:
        lk, sk = contribution["language_object_key"], contribution["society_object_key"]
        lo = context[lk]
        so = context[sk] if sk is not None else None
        point = so.get("analysis_point", {}) if so else None
        lat = point.get("latitude") if point and spec.parameters.spatial else None
        lon = point.get("longitude") if point and spec.parameters.spatial else None
        phy = lo.get("phylogeny", {})
        contributions.append(
            dict(
                contribution,
                original_language_id=languages[lk].object_id,
                original_society_id=societies[sk].object_id if sk else None,
                language_name=lo["name"],
                society_name=so["name"] if so else None,
                society_collection_id=so["society_collection_id"] if so else None,
                language_glottocode=lo["glottocode"],
                society_glottocode=so["glottocode"] if so else None,
                latitude=lat,
                longitude=lon,
                society_point=point,
                society_area=so["area"] if so else None,
                language_phylogeny=phy,
                phylogeny_reference_id=phy.get("reference_id"),
                phylogeny_reference_kind=reference_kinds.get(
                    phy.get("reference_id"), phy.get("reference_kind")
                ),
                donor_glottocode=phy.get("donor_glottocode"),
                language_classification=lo.get("classification", {}),
                family_root=lo.get("classification", {}).get("language_classification_root_code"),
                society_area_label=so["area"].get("area") if so else None,
                language_native_point=lo.get("native_point"),
                society_native_point=so.get("native_point") if so else None,
                language_exact_tree=lo.get("exact_tree"),
                catalog_sources=[
                    reader.location("/objects/" + k, catalog=True).model_dump(mode="json")
                    for k in (lk, sk)
                    if k is not None
                ],
                **expanded[lk, sk],
            )
        )
    n = Counter(row["language_object_key"] for row in contributions)
    for row in contributions:
        row["n_societies"] = n[row["language_object_key"]] if needs_social else 0
    counts = dict(preview.sample)
    missing = dict(counts.pop("all_missing_reasons"))
    wide_exclusions["duplicate_expansion"] = missing.pop("duplicate_expansion", 0)
    counts.update(
        wide_rows=len(source.rows),
        societies=sum(r["society_object_key"] is not None for r in contributions),
        multi_society_languages=sum(number > 1 for number in n.values()),
        maximum_societies_per_language=max(n.values(), default=0) if needs_social else 0,
        all_missing_reasons=missing,
        wide_exclusions=dict(wide_exclusions),
        denominator="unique_frozen_language_society_pairs_within_scope"
        if needs_social
        else "unique_frozen_languages_within_scope",
    )
    eligibility = c.Eligibility.model_validate(counts)
    facts = dict(
        specification=spec,
        preview=preview,
        rows=contributions,
        candidate_rows=candidates,
        counts=eligibility,
        wide_dispositions=dispositions,
        needs_social=needs_social,
        terms=resolved_terms(preview),
        design=design_review(preview),
        y_inventory=ycodes,
        bindings=dict(
            source_preparation_id=source.id,
            population_id=source.population.id,
            matching_id=source.matching.id,
            catalog_context_id=catalog.id,
            tree_sha256=catalog.header.get("bindings", {}).get("tree_identity")
            if needs_phylogeny
            else None,
        ),
    )
    if preview.issues:
        issue = preview.issues[0]
        fail(
            issue.code,
            issue.message,
            targets=[{"variable_id": issue.variable_id}] if issue.variable_id else (),
            partial=facts,
        )
    if preview.design["additional_nullity"] and spec.family_decomposition is None:
        fail(
            "fixed_design_rank_deficient",
            "共同样本中有额外固定项共线；不能仅依赖先验宣称各项对比已可识别。",
            partial=facts,
        )
    return facts


def public_issue(reader, failure):
    locations = []
    for target in failure.targets:
        if "row_index" in target:
            locations.append(reader.location(f"/rows/{target['row_index']}"))
        elif "object_key" in target:
            locations.append(reader.location("/objects/" + target["object_key"], catalog=True))
        elif "variable_id" in target:
            for var in reader.source.variables:
                if var.description.id == target["variable_id"]:
                    locations.append(
                        reader.location(f"/measurements/{pointer_part(var.description.id)}")
                    )
    if "binding" in failure.code or failure.code == "society_collection_conflict":
        category, owner, actions = "binding", "host", ["resolve_original_frozen_binding"]
    elif failure.code in {"required_context_unavailable", "catalog_object_missing"}:
        category, owner, actions = "context", "data_modeling", ["inspect_original_catalog_evidence"]
    elif failure.stage in {"observations", "wide_rows"} or "conflict" in failure.code:
        category, owner, actions = (
            "source_conflict",
            "data_modeling",
            [
                "inspect_original_observations",
                "resolve_source_conflict_without_automatic_selection",
            ],
        )
    else:
        category, owner, actions = (
            "support",
            "researcher",
            [
                "inspect_common_support_and_measurement",
                "revise_explicit_specification",
                "retain_insufficient_data_finding",
            ],
        )
    return PublicIssue(
        code=failure.code,
        stage=failure.stage,
        category=category,
        message=failure.message,
        unit="specified_common_support",
        reference="original_frozen_preparation_and_specification",
        locations=locations,
        next_actions=actions,
        responsibility=owner,
    )


def review_support(reader, specification) -> c.SupportReview:
    spec = c.parse_specification(specification)
    binding = reader.binding()
    facts, failure = None, None
    issues = list(binding.issues)
    if binding.state == "verified":
        try:
            facts = collect_support(reader, spec)
        except SupportFailure as error:
            failure, facts = error, error.partial
            issues = [public_issue(reader, error)]
    completed = (
        STAGES if facts is not None and failure is None else failure.completed if failure else []
    )
    stopped = None if failure is None and not issues else failure.stage if failure else "bindings"
    identity = method_identity()
    return c.SupportReview(
        review_id=key(
            "relationship-support-review-v3",
            dict(
                method_identity=identity,
                binding=binding.model_dump(mode="json"),
                specification=spec.model_dump(mode="json"),
            ),
        ),
        method_identity=identity,
        binding=binding,
        specification=spec,
        status="blocked" if issues else "supported",
        issues=issues,
        checks=dict(
            completed_stages=completed,
            stopped_stage=stopped,
            scanned_wide_rows=failure.scanned
            if failure
            else len(reader.source.rows)
            if facts
            else 0,
            total_wide_rows=len(reader.source.rows),
            exhaustive_within_support_checks=bool(
                facts and (failure is None or failure.stage == "common_design")
            ),
            not_checked=[
                *(STAGES[STAGES.index(stopped) + 1 :] if stopped in STAGES else []),
                *_NOT_CHECKED,
            ],
        ),
        counts=facts["counts"] if facts else None,
        terms=facts["terms"] if facts else [],
        planned_contrasts=facts["preview"].planned_contrasts if facts and facts["design"] else [],
        design=facts["design"] if facts else None,
    )


def summarize_wide(reader, query=None, *, specification=None):
    """Combine original data coverage with the selected model's common support."""
    summary = reader.summary(query)
    if specification is None:
        return summary
    try:
        support = collect_support(reader, specification)
    except SupportFailure as failure:
        summary.issues = [public_issue(reader, failure).model_dump(mode="json")]
        return summary
    _, _, rows = reader.selected_rows(summary.query)
    native = {(r["language_id"], r["society_id"]) for r in rows}
    native_languages = {lid for lid, _ in native}
    kept = [
        r
        for r in support["rows"]
        if (r["original_language_id"], r["original_society_id"]) in native
        or (r["original_society_id"] is None and r["original_language_id"] in native_languages)
    ]
    kept_ids = {(r["original_language_id"], r["original_society_id"]) for r in kept}
    pairs = {(r["language_id"], r["society_id"]) for r in rows if r["society_id"] is not None}
    summary.sample_languages = len({r["original_language_id"] for r in kept})
    summary.sample_pairs = sum(r["original_society_id"] is not None for r in kept)
    summary.mixed_languages = len(
        {lid for lid, _ in kept_ids} & {lid for lid, sid in pairs if (lid, sid) not in kept_ids}
    )
    return summary
