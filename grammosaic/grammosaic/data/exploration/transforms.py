"""Explicit immutable products on original records, with frozen processing parameters."""

from collections import Counter, defaultdict
from math import isfinite

from research_methods.transforms import composite_value, formula, numerical_value

from grammosaic.data.exploration.types import (
    ExplorationCoverage,
    ExplorationQuery,
    TransformCommand,
    TransformProduct,
)
from grammosaic.data.measurements.derived import (
    derived_definition,
    derived_interpretation,
    derived_observation,
    direct_input_record,
)
from grammosaic.data.measurements.models import Category, ValueDomain
from grammosaic.data.measurements.semantics import numeric_measurement
from grammosaic.errors import InvalidInputError


def _definition_description(kind, method, variables, fixed, domain):
    """Describe mechanical meaning without inventing a scientific interpretation."""
    inputs = "; ".join(
        f"x{i + 1} = {v.measurement.name} [{v.variable_id}]"
        + (f": {v.measurement.definition}" if v.measurement.definition else "")
        for i, v in enumerate(variables)
    )
    if kind in {"binary", "category_merge", "category_order", "category_score"}:
        source_labels = {
            str(c.code): str(c.label or c.code)
            for c in variables[0].measurement.value_domain.categories
        }
        rule = "; ".join(
            f"{source_labels.get(code, code)} [{code}] → {value}"
            for code, value in fixed["mapping"].items()
        )
        operation = {
            "binary": "Binary membership encoding",
            "category_merge": (
                "Category recoding (unmapped substantive categories retain their codes)"
            ),
            "category_order": "Categories with an explicitly declared ordinal order",
            "category_score": "Fixed numeric scores assigned to categories",
        }[kind]
        rule = f"{operation}: {rule}."
    elif kind == "affine":
        rule = f"Output = {method.multiplier} × x1 + {method.offset}."
    elif kind == "numeric":
        rule = f"Output = {method.function}(x1); defined only for strictly positive input values."
    elif kind == "bin":
        rule = (
            "Fixed interval encoding: "
            + "; ".join(f"{c.code} = {c.label}" for c in domain.categories)
            + ". Each finite cutpoint belongs to the lower interval."
        )
    elif kind == "formula":
        rule = f"Output = {method.expression}. Inputs follow the x1, x2, … order above."
    else:
        meanings = {
            "sum": "sum of all inputs",
            "mean": "arithmetic mean of all inputs",
            "weighted_mean": f"weighted mean of all inputs with weights {method.weights}",
            "count": "count of inputs equal to 1 (every input must be binary 0 or 1)",
            "any": "1 if any input equals 1, otherwise 0 (every input must be binary 0 or 1)",
            "all": "1 if every input equals 1, otherwise 0 (every input must be binary 0 or 1)",
        }
        rule = f"Output = {meanings[method.mode]}."
    scale = f" Output scale: {domain.declared_scale}; unit: {domain.unit or 'none'}."
    if domain.category_order is not None:
        scale += f" Explicit category order: {domain.category_order}."
    conditions = (
        " Missing, unresolved and other unavailable source states remain unavailable; "
        "undefined arithmetic produces transform_undefined with a reason."
    )
    if kind in {"formula", "composite"}:
        conditions += " Each object requires exactly one usable observation for every input."
    return f"For objects of the direct input measurement(s), {inputs}. {rule}{scale}{conditions}"


def coverage(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row.object_key].append(row)
    counts = Counter()
    for originals in groups.values():
        row = originals[0]
        observed = row.observation_id is not None
        usable = any(r.status == "usable" for r in originals)
        counts.update(
            dict(
                units=1,
                observed_units=observed,
                unobserved_units=not observed,
                units_with_usable_value=usable,
                units_without_usable_value=not usable,
                single_usable_units=len(originals) == 1 and usable,
                multiple_observation_units=len(originals) > 1,
                observation_records=len(originals) if observed else 0,
                missing_glottocode_units=row.glottocode is None,
                missing_classification_units=row.family_root is None,
                missing_location_units=row.latitude is None or row.longitude is None,
            )
        )
    return ExplorationCoverage(
        **{k: counts[k] for k in ExplorationCoverage.model_fields if k != "status_counts"},
        status_counts=dict(Counter(r.status for r in rows)),
    )


def _all_rows(
    assets,
    catalog,
    query,
    products,
    *,
    interpretations=None,
    measurement_definitions=None,
    category_selections=None,
):
    from grammosaic.data.exploration.reader import read_observations

    population = read_observations(
        assets,
        catalog,
        query,
        products=products,
        interpretations=interpretations,
        measurement_definitions=measurement_definitions,
    )
    if category_selections:
        from grammosaic.data.exploration.selection import apply_category_selection

        rows = []
        for variable in population.variables:
            originals = [
                r for r in population.observations if r.variable_id == variable.variable_id
            ]
            rows.extend(
                apply_category_selection(originals, category_selections.get(variable.variable_id))
            )
        population = population.model_copy(update={"observations": rows})
    selected = set(population.query.variables)
    return population.model_copy(
        update={"variables": [v for v in population.variables if v.variable_id in selected]}
    ), [r for r in population.observations if r.variable_id in selected]


def _actual_domain_rows(rows):
    # A code product has no measured result outside its saved domain. The
    # reader exposes explicit unavailable cells there for exploration, but a
    # subsequent transform must not extend that product's provenance domain.
    outside_keys = {row.object_key for row in rows if row.outside_measurement_scope}
    return [row for row in rows if row.object_key not in outside_keys]


def execute_transform(
    read_assets,
    catalog,
    command,
    *,
    products=None,
    interpretations=None,
    measurement_definitions=None,
    research_id=None,
    category_selections=None,
):
    command = TransformCommand.model_validate(command)
    products = products or {}
    ids, method = command.input_variable_ids, command.method
    kind = method.kind
    if kind == "reduction":
        raise InvalidInputError("Reduction requires fitting and explicit component materialization")
    if command.output_variable_id in catalog.cards or command.output_variable_id in products:
        raise InvalidInputError("Output variable identity already exists")
    scope = command.scope or ExplorationQuery(variables=ids)
    if not set(ids) <= set(scope.variables):
        raise InvalidInputError("Transform inputs must be displayed in estimation scope")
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
    variables = full.variables

    def identity(variable):
        return (
            variable.object_binding.source if variable.object_binding else None,
            variable.object_binding.object_table if variable.object_binding else None,
            variable.unit,
            variable.collection_id,
        )

    if len({str(identity(v)) for v in variables}) != 1:
        raise InvalidInputError(
            "Inputs must share an original source, object table, unit and collection"
        )
    anchor = variables[0].measurement
    domain = ValueDomain()
    input_definitions = [v.measurement for v in variables]
    input_interpretations = {
        v.variable_id: (v.adopted_interpretations or [v.interpretation]) for v in variables
    }
    numeric = [
        numeric_measurement(v.measurement, input_interpretations[v.variable_id]) for v in variables
    ]
    category = kind in {"category_merge", "binary", "category_order", "category_score"}
    if category and numeric[0]:
        raise InvalidInputError("Category processing requires a categorical variable")
    binary_composite = kind == "composite" and method.mode in {"count", "any", "all"}
    if not category and not all(numeric) and not binary_composite:
        raise InvalidInputError("Numeric processing requires continuous input variables")
    fixed = {}
    if category:
        declared = [str(c.code) for c in anchor.value_domain.categories]
        observed = {str(r.value) for r in rows if r.status == "usable"}
        known = set(declared) | observed
        meanings = {
            str(rule.code): rule.semantic
            for interpretation in [variables[0].interpretation, *input_interpretations[ids[0]]]
            for rule in interpretation.category_rules
        }
        nonsubstantive = {code for code in declared if meanings.get(code) != "substantive"}
        substantive = known - nonsubstantive
        labels = {str(c.code): str(c.label or c.code) for c in anchor.value_domain.categories}
        order = list(dict.fromkeys([*(c for c in declared if c in substantive), *sorted(observed)]))
        if kind == "category_merge":
            mapping = {m.from_code: m.to_code for m in method.mapping}
            unknown = set(mapping) - known
            if unknown:
                raise InvalidInputError(
                    "Undeclared input categories in mapping: " + ", ".join(sorted(unknown))
                )
            excluded = (set(mapping) | set(mapping.values())) & nonsubstantive
            if excluded:
                raise InvalidInputError(
                    "Omit non-substantive categories from the merge mapping: "
                    + ", ".join(
                        f"{code} ({meanings.get(code, 'uninterpreted')})"
                        for code in sorted(excluded)
                    )
                    + ". Their original missing or unresolved state is retained automatically; "
                    "change the adopted interpretation first only when evidence supports it."
                )
            mapping = {c: mapping.get(c, c) for c in order}
            source_labels = dict(labels)
            labels = {
                target: " or ".join(
                    f"{source_labels.get(code, code)} [{code}]"
                    for code in order
                    if mapping[code] == target
                )
                for target in dict.fromkeys(mapping.values())
            }
            labels.update({m.to_code: m.label for m in method.mapping if m.label is not None})
            declared_order = anchor.value_domain.category_order
            positions = defaultdict(list)
            for i, c in enumerate(c for c in (declared_order or []) if str(c) in mapping):
                positions[mapping[str(c)]].append(i)
            adjacent = all(max(p) - min(p) + 1 == len(p) for p in positions.values())
            domain.declared_scale = (
                "ordinal" if declared_order is not None and adjacent else "nominal"
            )
            if domain.declared_scale == "ordinal":
                domain.category_order = list(
                    dict.fromkeys(mapping[str(c)] for c in declared_order if str(c) in mapping)
                )
            output_codes = list(dict.fromkeys(mapping.values()))
        elif kind == "binary":
            if (
                len(set(method.selected_codes)) != len(method.selected_codes)
                or set(method.selected_codes) - substantive
            ):
                raise InvalidInputError(
                    "Selected categories must be unique substantive source codes"
                )
            mapping = {c: "1" if c in method.selected_codes else "0" for c in order}
            output_codes = ["0", "1"]
            labels = {
                code: " or ".join(f"{labels.get(c, c)} [{c}]" for c in order if mapping[c] == code)
                or "Empty complementary category set"
                for code in output_codes
            }
            domain.declared_scale, domain.unit = "nominal", None
        elif kind == "category_order":
            if (
                len(set(method.ordered_codes)) != len(method.ordered_codes)
                or set(method.ordered_codes) != substantive
            ):
                raise InvalidInputError(
                    "Category order must include every substantive source category once"
                )
            mapping = {c: c for c in order}
            output_codes = [*method.ordered_codes, *(c for c in order if c not in substantive)]
            domain.declared_scale = "ordinal"
            domain.category_order = list(method.ordered_codes)
        else:
            scores = {item.code: item.score for item in method.scores}
            if set(scores) != substantive:
                raise InvalidInputError("Scores require one finite score per substantive category")
            mapping, output_codes = scores, []
            domain.declared_scale, domain.unit = "continuous", "score"
        domain.categories = [Category(code=c, label=labels.get(c, c)) for c in output_codes]
        fixed = {"mapping": mapping, "labels": {c: labels.get(c, c) for c in output_codes}}
    else:
        fixed = method.model_dump(exclude={"kind"})
        domain.declared_scale, domain.categories = "continuous", []
        if kind == "bin":
            domain.declared_scale = "ordinal"
            cuts = fixed["cutpoints"]
            fixed["actual_bins"] = len(cuts) + 1
            fixed["boundary"] = "left_open_right_closed"
            edges = ["−∞", *[str(c) for c in cuts], "∞"]
            domain.categories = [
                Category(code=str(i + 1), label=f"({edges[i]}, {edges[i + 1]}]")
                for i in range(len(cuts) + 1)
            ]
            domain.unit = None
            domain.category_order = [category.code for category in domain.categories]
        elif kind in {"affine", "formula"}:
            domain.unit = method.unit
        elif kind == "numeric":
            domain.unit = f"{method.function}({anchor.value_domain.unit or 'source unit'})"
        elif kind == "composite":
            units = [v.measurement.value_domain.unit for v in variables]
            if method.mode in {"sum", "mean", "weighted_mean"} and len(set(units)) != 1:
                raise InvalidInputError(
                    "Composite inputs require matching units; convert units explicitly first"
                )
            domain.unit = method.unit or (
                "count"
                if method.mode == "count"
                else "dimensionless"
                if method.mode in {"any", "all"}
                else units[0]
            )
        if kind == "composite" and method.mode in {"any", "all"}:
            domain.declared_scale = "nominal"
            domain.categories = [Category(code=str(v), label=str(v)) for v in (0, 1)]
            domain.unit = None
    if category_selections:
        fixed["input_category_selections"] = category_selections
    try:
        evaluate = formula(method.expression, len(ids)) if kind == "formula" else None
    except ValueError as exc:
        raise InvalidInputError(str(exc)) from exc
    counts, outputs = Counter(), []
    groups = defaultdict(lambda: defaultdict(list))
    for r in rows:
        groups[r.object_key][r.variable_id].append(r)
    work = (
        rows
        if len(ids) == 1 and kind not in {"formula", "composite"}
        else [next(iter(group.values()))[0] for group in groups.values()]
    )
    for original in work:
        row = original.model_copy(deep=True)
        row.variable_id = command.output_variable_id
        row.raw_record = {"inputs": {original.variable_id: [direct_input_record(original)]}}
        if len(ids) > 1 or kind in {"formula", "composite"}:
            g = groups[original.object_key]
            row.raw_record = {
                "inputs": {
                    identifier: [direct_input_record(r) for r in g.get(identifier, [])]
                    for identifier in ids
                }
            }
            row.unit_observation_count = 1
            row.unit_usable = True
            row.ordinal = None
            row.observation_id = "derived:" + row.object_key
            row.raw_value = None
            row.raw_code = None
            reason = None
            if any(
                len(g.get(identifier, [])) != 1 or g[identifier][0].unit_observation_count > 1
                for identifier in ids
            ):
                reason = "ambiguous_duplicate_inputs"
            elif any(g[identifier][0].status != "usable" for identifier in ids):
                unavailable = next(
                    g[identifier][0] for identifier in ids if g[identifier][0].status != "usable"
                )
                row.status = unavailable.status
                reason = "unavailable_input:" + unavailable.variable_id + ":" + unavailable.status
            if reason:
                row.status = (
                    row.status if reason.startswith("unavailable_input:") else "transform_undefined"
                )
                row.transform_reason, row.value, row.unit_usable = reason, None, False
            else:
                row.status = "usable"
        selected_inputs = (
            [r for identifier in ids for r in groups[row.object_key].get(identifier, [])]
            if len(ids) > 1 or kind in {"formula", "composite"}
            else [original]
        )
        if row.status == "usable" and any(not r.selection_eligible for r in selected_inputs):
            row.status = "outside_category_selection"
            row.transform_reason = "Input category was not included in this material use"
            row.value, row.unit_usable = None, False
        # Output has its own eligibility; any input exclusion remains an explicit
        # unavailable output, not a restriction reinterpreted in the output code domain.
        row.selection_eligible = True
        if row.status == "usable":
            try:
                values = (
                    [float(groups[row.object_key][identifier][0].value) for identifier in ids]
                    if kind in {"formula", "composite"}
                    else []
                )
                if category:
                    value = fixed["mapping"][str(row.value)]
                elif kind == "formula":
                    value = evaluate(values)
                elif kind == "composite":
                    value = composite_value(method.mode, values, weights=method.weights or ())
                else:
                    value = numerical_value(
                        kind,
                        float(row.value),
                        **(
                            {"multiplier": method.multiplier, "offset": method.offset}
                            if kind == "affine"
                            else {"cutpoints": fixed["cutpoints"]}
                            if kind == "bin"
                            else {"function": method.function}
                        ),
                    )
                if not isinstance(value, str) and (
                    isinstance(value, complex) or not isfinite(value)
                ):
                    raise ValueError("nonfinite_result")
                row.value = value
            except (ValueError, OverflowError, ZeroDivisionError):
                row.status, row.value = "transform_undefined", None
                row.transform_reason = (
                    "nonpositive_log_input"
                    if kind == "numeric"
                    and method.function in {"ln", "log10"}
                    and float(original.value) <= 0
                    else ("binary_inputs_required" if binary_composite else "undefined_math")
                )
                row.unit_usable = False if row.unit_observation_count <= 1 else None
            counts["changed"] += row.value != original.value
        counts[row.status] += 1
        outputs.append(row)
    domain.datatype = "decimal" if domain.declared_scale == "continuous" else "string"
    for row in outputs:
        derived_observation(row, categorical=bool(domain.categories))
    source_ids = list(
        dict.fromkeys(
            source
            for identifier in ids
            for source in (
                products[identifier].source_variable_ids if identifier in products else [identifier]
            )
        )
    )
    definition = derived_definition(
        identifier=command.output_variable_id,
        name=command.name or f"{anchor.name} ({kind})",
        description=_definition_description(kind, method, variables, fixed, domain),
        anchor=anchor,
        domain=domain,
        inputs=input_definitions,
        input_interpretations=input_interpretations,
        execution_ref=command.output_variable_id,
        operation=kind,
        parameters=fixed,
        research_id=research_id,
    )
    return TransformProduct(
        variable_id=definition.id,
        source_variable_ids=source_ids,
        input_variable_ids=ids,
        read_assets_id=read_assets.id,
        definition=definition,
        interpretation=derived_interpretation(definition),
        input_definitions=input_definitions,
        input_interpretations=input_interpretations,
        command=command,
        fixed_parameters=fixed,
        estimation_status="not_applicable",
        estimation_members=None,
        application_members=sorted(groups),
        operation_chain=[
            {
                "input_variable_ids": ids,
                "method": method.model_dump(mode="json"),
                "parameters": fixed,
            },
        ],
        counts=dict(counts),
        observations=outputs,
    )
