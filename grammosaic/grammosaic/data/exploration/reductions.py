"""Frozen, equally weighted reduction fits on unambiguous original objects."""

from collections import Counter, defaultdict

from research_methods.reduction import (
    fit_reduction_values,
    project_reduction_values,
)

from grammosaic.data.exploration.measurement_reading import display_codes
from grammosaic.data.exploration.source_checks import reduction_checks
from grammosaic.data.exploration.transforms import _actual_domain_rows, _all_rows
from grammosaic.data.exploration.types import (
    ExplorationQuery,
    ReductionCoefficient,
    ReductionComponent,
    ReductionFit,
    ReductionScore,
    TransformCommand,
    TransformProduct,
    TransformRequest,
)
from grammosaic.data.measurements.derived import (
    derived_definition,
    derived_interpretation,
    derived_observation,
    direct_input_record,
)
from grammosaic.data.measurements.models import ValueDomain
from grammosaic.data.measurements.semantics import numeric_measurement
from grammosaic.errors import InvalidInputError


def fit_reduction(
    read_assets,
    catalog,
    request,
    *,
    calculation_id,
    products=None,
    interpretations=None,
    measurement_definitions=None,
    research_id=None,
    category_selections=None,
):
    request = TransformRequest.model_validate(request)
    if request.method.kind != "reduction":
        raise InvalidInputError("A reduction method is required")
    products = products or {}
    ids = request.input_variable_ids
    scope = request.scope or ExplorationQuery(variables=ids)
    if not set(ids) <= set(scope.variables):
        raise InvalidInputError("Reduction inputs must be displayed in estimation scope")
    estimate_query = scope.model_copy(update={"variables": ids, "sample_variables": None})
    if request.estimation_basis == "common_sample":
        estimate_query = scope.model_copy(
            update={
                "variables": list(
                    dict.fromkeys([*ids, *(scope.sample_variables or scope.variables)])
                )
            }
        )
    estimate, estimate_rows = _all_rows(
        read_assets,
        catalog,
        estimate_query,
        products,
        interpretations=interpretations,
        measurement_definitions=measurement_definitions,
        category_selections=category_selections,
    )
    members = matching = sample = None
    if request.estimation_basis == "common_sample":
        from grammosaic.data.exploration.sampling import select_population_sample

        sample = select_population_sample(
            read_assets, estimate, estimate_rows, estimate_query.variables
        )
        members, matching = set(sample["common_member_keys"]), sample["matching"]
    full, rows = _all_rows(
        read_assets,
        catalog,
        ExplorationQuery(variables=ids),
        products,
        interpretations=interpretations,
        measurement_definitions=measurement_definitions,
        category_selections=category_selections,
    )
    rows = _actual_domain_rows(rows)
    by_id = {v.variable_id: v for v in full.variables}
    variables = [by_id[i] for i in ids]
    identities = {
        (
            str(v.object_binding.source) if v.object_binding else None,
            v.object_binding.object_table if v.object_binding else None,
            v.unit,
        )
        for v in variables
    }
    collections = {v.collection_id for v in variables if v.collection_id is not None}
    if len(identities) != 1 or len(collections) > 1:
        raise InvalidInputError(
            "Inputs must share an original source, object table, unit and collection"
        )
    numeric = [
        numeric_measurement(v.measurement, v.adopted_interpretations or [v.interpretation])
        for v in variables
    ]
    algorithm = request.method.algorithm

    def group(observations):
        groups = defaultdict(lambda: defaultdict(list))
        for row in observations:
            if row.variable_id in ids:
                groups[row.object_key][row.variable_id].append(row)
        return groups

    def unavailable(g):
        if any(len(g[i]) != 1 or g[i][0].unit_observation_count > 1 for i in ids):
            return "transform_undefined", "ambiguous_duplicate_inputs"
        for i in ids:
            r = g[i][0]
            if r.status != "usable" or r.unit_usable is not True:
                return (
                    r.status if r.status != "usable" else "transform_undefined",
                    "unavailable_input:" + i + ":" + r.status,
                )
        if any(not g[i][0].selection_eligible for i in ids):
            return (
                "outside_category_selection",
                "Input category was not included in this material use",
            )
        return None

    estimate_groups, groups = group(estimate_rows), group(rows)
    fit_keys = sorted(
        k
        for k, g in estimate_groups.items()
        if (members is None or k in members) and unavailable(g) is None
    )
    if len(fit_keys) < 2:
        raise InvalidInputError(
            "Reduction requires at least two complete unambiguous fitting objects"
        )
    columns = {i: [estimate_groups[k][i][0].value for k in fit_keys] for i in ids}
    labels = {}
    for i, continuous in zip(ids, numeric, strict=True):
        if not continuous:
            display_codes(columns[i], i)
            categories = by_id[i].measurement.value_domain.categories
            display_codes((c.code for c in categories), i)
            labels[i] = {str(c.code): str(c.label or c.code) for c in categories}
    try:
        parameters = fit_reduction_values(
            columns,
            numeric,
            algorithm=algorithm,
            names={i: by_id[i].measurement.name for i in ids},
        )
    except ValueError as exc:
        raise InvalidInputError(str(exc)) from exc
    specs = parameters["features"]
    for feature in specs:
        if feature["category"] is not None:
            code = str(feature["category"])
            feature["label"] = labels[feature["variable_id"]].get(code, code)
    vt = parameters["components"]
    eigenvalues = parameters["eigenvalues"]
    total = parameters["total_inertia"]
    components, cumulative = [], 0.0
    for j, (eigenvalue, axis) in enumerate(zip(eigenvalues, vt, strict=True), 1):
        ratio = float(eigenvalue / total)
        cumulative += ratio
        components.append(
            ReductionComponent(
                index=j,
                name=f"{algorithm.upper()} {j}",
                eigenvalue=float(eigenvalue),
                explained_ratio=ratio,
                cumulative_ratio=cumulative,
                coefficients=[
                    ReductionCoefficient(
                        variable_id=s["variable_id"],
                        category=str(s["category"]) if s["category"] is not None else None,
                        label=s["label"],
                        coefficient=float(c),
                        contribution=float(c * c),
                    )
                    for s, c in zip(specs, axis, strict=True)
                ],
            )
        )
    scores, counts = [], Counter()
    for key, g in groups.items():
        failure = unavailable(g)
        if failure is None:
            try:
                values = project_reduction_values({i: g[i][0].value for i in ids}, parameters)
                status, reason = "usable", None
            except ValueError as exc:
                values, status, reason = None, "transform_undefined", str(exc)
        else:
            status, reason = failure
            values = None
        scores.append(ReductionScore(object_key=key, values=values, status=status, reason=reason))
        counts[status] += 1
        if reason:
            counts[reason] += 1
    counts["fitted"] = len(fit_keys)
    counts["estimation_candidates"] = len(estimate_groups)
    counts["estimation_excluded"] = len(estimate_groups) - len(fit_keys)
    for key, g in estimate_groups.items():
        failure = unavailable(g)
        if failure is not None:
            counts["estimation_excluded:" + failure[1]] += 1
        elif members is not None and key not in members:
            counts["estimation_excluded:outside_common_sample"] += 1
    source_ids = list(
        dict.fromkeys(
            s for i in ids for s in (products[i].source_variable_ids if i in products else [i])
        )
    )
    chain = []
    fixed = dict(
        algorithm=algorithm,
        features=specs,
        components=vt,
        weighting="original_object_equal",
        inertia="raw",
        scaling="population",
        scope=scope.model_dump(mode="json"),
        estimation_basis=request.estimation_basis,
        sign_orientation="largest_absolute_encoded_coefficient_positive",
        tied_eigenvalue_axes=parameters["tied_eigenvalue_axes"],
    )
    if category_selections:
        fixed["input_category_selections"] = category_selections
    if matching is not None:
        fixed["matching"] = matching
    chain.append(
        dict(
            input_variable_ids=ids, method=request.method.model_dump(mode="json"), parameters=fixed
        )
    )
    return ReductionFit(
        input_checks=reduction_checks(read_assets, full, estimate, sample),
        id=calculation_id,
        research_id=research_id,
        request=request,
        read_assets_id=read_assets.id,
        input_definitions=[v.measurement for v in variables],
        input_interpretations={
            v.variable_id: (v.adopted_interpretations or [v.interpretation]) for v in variables
        },
        source_variable_ids=source_ids,
        fixed_parameters=fixed,
        estimation_status="estimated",
        estimation_members=fit_keys,
        application_members=sorted(groups),
        counts=dict(counts),
        components=components,
        scores=scores,
        observations=rows,
        operation_chain=chain,
    )


def component_product(fit, index, output_variable_id):
    """Materialize one saved axis without rereading inputs or refitting."""
    fit = ReductionFit.model_validate(fit)
    if not 1 <= index <= len(fit.components):
        raise InvalidInputError("Unknown reduction component")
    ids = fit.request.input_variable_ids
    if output_variable_id in ids or not output_variable_id.strip():
        raise InvalidInputError("Component requires a new nonempty variable identity")
    groups = defaultdict(lambda: defaultdict(list))
    for row in fit.observations:
        groups[row.object_key][row.variable_id].append(row)
    observations = []
    for score in fit.scores:
        g = groups[score.object_key]
        row = next(iter(g.values()))[0].model_copy(deep=True)
        row.variable_id, row.observation_id = output_variable_id, "derived:" + row.object_key
        row.ordinal, row.raw_value, row.raw_code = None, None, None
        row.raw_record = {"inputs": {i: [direct_input_record(r) for r in g[i]] for i in ids}}
        row.unit_observation_count = 1
        row.unit_usable = score.status == "usable"
        row.selection_eligible = True
        row.status, row.transform_reason = score.status, score.reason
        row.value = score.values[index - 1] if score.values is not None else None
        row.value_present = row.value is not None
        observations.append(row)
    axis_name = fit.components[index - 1].name
    fixed = {**fit.fixed_parameters, "calculation_id": fit.id, "component": index}
    definition = derived_definition(
        identifier=output_variable_id,
        name=f"{fit.request.name} · {axis_name}" if fit.request.name else axis_name,
        description=_component_definition(fit, index),
        anchor=fit.input_definitions[0],
        domain=ValueDomain(declared_scale="continuous", datatype="decimal", unit="dimensionless"),
        inputs=fit.input_definitions,
        input_interpretations=fit.input_interpretations,
        execution_ref=fit.id,
        operation=fit.request.method.algorithm,
        parameters=fixed,
        research_id=fit.research_id,
    )
    for row in observations:
        derived_observation(row, categorical=False)
    return TransformProduct(
        input_checks=fit.input_checks,
        variable_id=output_variable_id,
        source_variable_ids=fit.source_variable_ids,
        input_variable_ids=ids,
        read_assets_id=fit.read_assets_id,
        definition=definition,
        interpretation=derived_interpretation(definition),
        input_definitions=fit.input_definitions,
        input_interpretations=fit.input_interpretations,
        command=TransformCommand(**fit.request.model_dump(), output_variable_id=output_variable_id),
        fixed_parameters=fixed,
        estimation_status=fit.estimation_status,
        estimation_members=fit.estimation_members,
        application_members=fit.application_members,
        operation_chain=[
            {**fit.operation_chain[-1], "parameters": fixed},
        ],
        counts=fit.counts,
        observations=observations,
    )


def _component_definition(fit, index):
    """Explain a saved axis using its executed encoding, not an invented construct."""
    component = fit.components[index - 1]
    inputs = {item.id: item for item in fit.input_definitions}
    terms = []
    for feature, coefficient in zip(
        fit.fixed_parameters["features"],
        fit.fixed_parameters["components"][index - 1],
        strict=True,
    ):
        name = inputs[feature["variable_id"]].name
        if feature["category"] is not None:
            name = f"indicator({name} = {feature['label']})"
        terms.append(
            f"{coefficient:.6g} × ({name} − {feature['center']:.6g}) / {feature['scale']:.6g}"
        )
    input_meanings = "; ".join(
        f"{item.name}: {item.definition or 'source definition not supplied'}"
        for item in fit.input_definitions
    )
    return (
        f"{component.name} score per {fit.input_definitions[0].observation_unit}. "
        f"Inputs: {input_meanings}. Score = {' + '.join(terms)} "
        "(displayed coefficients rounded; stored parameters retain full precision). "
        f"This axis accounts for {component.explained_ratio:.2%} of fitted inertia. "
        "Objects used for fitting receive equal weight; stored centering, scaling and "
        "coefficients are reused for application without refitting. The largest absolute "
        "encoded coefficient is oriented positive; the sign does not imply a substantive "
        "ranking. Incomplete, ambiguous or unprojectable inputs have no score and retain "
        "their reasons. A substantive interpretation depends on the input measurements "
        "and these coefficients."
    )
