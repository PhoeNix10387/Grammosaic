"""Compare the actual inputs of a saved calculation against a newly opened installation."""

from collections import defaultdict

from grammosaic.data.exploration.types import ExplorationObservation, ExplorationQuery, InputCheck
from grammosaic.data.measurements.derived import product_dependencies, product_sha256
from grammosaic.data.measurements.semantics import declaration, same_declaration
from grammosaic.data.measurements.store import content_reference
from grammosaic.errors import ConflictError, InvalidInputError


def installed_reading(published, saved, readings):
    """Bind the chosen interpretation to the actual definition without editing the adoption."""
    if saved is None or published is saved:
        return published, readings
    original, current = content_reference(saved), content_reference(published)
    if original == current:
        return published, readings
    if saved.name != published.name and content_reference(
        saved.model_copy(update={"name": published.name})
    ) == current:
        # Labels can be local, without changing any definition or binding.
        return saved, readings
    if not same_declaration(saved, published):
        raise ConflictError(f"{published.id} 的来源定义或类别已变，请先核对原来的解释。")
    if any(r.measurement != original for r in readings):
        raise InvalidInputError("采用的判读与原定义不符。")
    return published, [r.model_copy(update={"measurement": current}) for r in readings]


def _selected_rows(rows, check):
    """Distinguish the complete selection from an explicitly fixed list of records."""
    objects, records = set(check.objects), set(check.records)
    for row in rows:
        if row.variable_id != check.variable_id:
            continue
        if (
            (objects or records)
            and row.object_key not in objects
            and row.observation_id not in records
        ):
            continue
        yield row


def _records(rows, check):
    for row in rows:
        # Preserve multiplicity and distinguish absence, an empty cell and a negative value.
        record = [
            row.object_key,
            row.observation_id,
            row.physical_state,
            row.value_present,
            row.raw_value,
            row.raw_code,
        ]
        if check.use == "estimate":
            record.append(row.glottocode)
        if check.use == "code":
            # Both the source position and the original record are visible in the mount.
            record.extend(
                [
                    row.name,
                    row.glottocode,
                    row.family_root,
                    row.family_name,
                    row.classification_status,
                    row.source_groups,
                    row.latitude,
                    row.longitude,
                    row.society_area,
                    row.ordinal,
                    row.raw_record,
                ]
            )
        yield record


def _fingerprint(rows, check, topology=None):
    # A script can choose the first observation. For arithmetic only the
    # multiset matters, including repeated records. Filter the scope first.
    selected = list(_selected_rows(rows, check))
    entries = [product_sha256(r) for r in _records(selected, check)]
    if check.use != "code":
        return product_sha256(sorted(entries))

    from grammosaic.data.exploration.list_membership import topology_for_objects

    # Read the mounted forest, not the global Glottolog release. A materials file
    # unions several columns in mount order; compare each column's paths by ID.
    tree = topology_for_objects(topology, {row.object_key for row in selected})
    return product_sha256(
        {
            "rows": entries,
            "languages": {v.object_key: v.model_dump(mode="json") for v in tree.languages},
            "nodes": {v.id: v.model_dump(mode="json") for v in tree.nodes},
            "edges": sorted((v.parent_id, v.child_id) for v in tree.edges),
        }
    )


def input_checks(population, *, source=None, code=None, estimate=False):
    """Freeze one compact comparison per used source column, including non-anchor inputs."""
    checks = []
    uses = defaultdict(list)
    if code is not None:
        for value in code.values:
            for use in value.sources:
                if use.file == source.file:
                    uses[use.variable_id].append(use)
    for column in population.variables:
        key = column.variable_id
        if source is not None and key not in source.variable_ids:
            continue
        measurement = column.measurement
        if measurement.derivation is not None:
            checks.append(
                InputCheck(
                    variable_id=key, use="product", sha256=column.source_measurement["sha256"]
                )
            )
            # Pointwise arithmetic needs only the frozen values. A script or an
            # estimation sample can also depend on the projected object attributes.
            if code is None and not estimate:
                continue
        elif not any(
            b.source.source in {"grambank", "wals", "dplace"} for b in measurement.bindings
        ):
            continue  # External files carry their own content and object bindings.
        objects, records = [], []
        if source is not None:
            anchor = key == code.anchor.variable_id and source.file == code.anchor.file
            if not anchor and len(uses[key]) == len(code.values):
                selected = [use for use in uses[key] if use.scope != "unused"]
                if not selected:
                    checks.append(InputCheck(variable_id=key, use="unused"))
                    continue
                if all(u.scope == "records" for u in selected):
                    records = sorted({r for u in selected for r in u.observation_ids})
                    objects = sorted({r for u in selected for r in u.object_keys})
            if population.member_list is not None and not objects and not records:
                objects = sorted(
                    {row.object_key for row in population.observations if row.variable_id == key}
                )
        scope = population.query.model_dump(
            exclude_none=True,
            include={
                "society_collection_id",
                "family_roots",
                "excluded_family_roots",
                "glottocodes",
                "society_areas",
                "excluded_society_areas",
            },
        )
        scope.update({k: v for k, v in (column.scope or {}).items() if k != "kind" and v})
        if column.collection_id and column.unit == "original_society_record":
            scope["society_collection_id"] = column.collection_id
        check = InputCheck(
            variable_id=key,
            use="code" if code else "estimate" if estimate else "values",
            scope=scope,
            objects=objects,
            records=records,
            definition_sha256=product_sha256(declaration(measurement)),
        )
        check.sha256 = _fingerprint(population.observations, check, population.topology)
        checks.append(check)
    return checks


def _links(data, scope, keys):
    from grammosaic.data.exploration.pairing import decision_table

    _, rows, _ = decision_table(
        data,
        scope["matching_language_source"],
        scope["society_collection_id"],
        dict.fromkeys(keys),
        None,
        None,
    )
    return product_sha256(rows)


def reduction_checks(data, full, estimate, sample):
    """Application values and estimation eligibility can depend on different columns."""
    checks = input_checks(full)
    if full is not estimate:
        scoped = input_checks(estimate, estimate=True)
        checks.extend(c for c in scoped if c not in checks)
    if sample and (matching := sample["matching"]):
        scope = {
            "matching_language_source": matching["language_source"],
            "society_collection_id": matching["society_collection_id"],
        }
        societies = sorted({s["society_key"] for s in sample["sample_sites"] if s["society_key"]})
        checks.append(
            InputCheck(
                variable_id=full.variables[0].variable_id,
                use="matching",
                scope=scope,
                objects=societies,
                sha256=_links(data, scope, societies),
            )
        )
    return checks


def _pointwise_checks(product, uses):
    """Map a union of selected outputs to their saved direct input rows."""
    if not uses or any(not (c.objects or c.records) for c in uses):
        return product.input_checks
    objects = {k for c in uses for k in c.objects}
    records = {r for c in uses for r in c.records}
    selected = [
        row for row in product.observations
        if row.object_key in objects or row.observation_id in records
    ]
    # A formula aggregates all observations per object, including absent or
    # ambiguous operands. A unary conversion can instead use one exact record.
    grouped = product.command.method.kind in {"formula", "composite"}
    checks = []
    for check in product.input_checks:
        inputs, keys, ids = [], set(objects), set()
        for row in selected:
            direct = row.raw_record["inputs"][check.variable_id]
            if grouped or row.object_key in keys or not direct[0]["observation_id"]:
                keys.add(row.object_key)
            else:
                ids.add(direct[0]["observation_id"])
            inputs.extend(direct)
        scoped = check.model_copy(update={"objects": sorted(keys), "records": sorted(ids)})
        if check.use == "values":
            frozen = (ExplorationObservation.model_validate(r) for r in inputs)
            scoped.sha256 = _fingerprint(frozen, scoped)
        checks.append(scoped)
    return checks


def _checks_by_product(dependencies, requested):
    """Accumulate all consumers before narrowing a shared ancestor's input scope."""
    uses, checks = defaultdict(list), {}
    for key, product in reversed(dependencies.items()):
        kind = product.command.method.kind
        direct = product.input_checks
        if key not in requested and kind in {
            "binary", "category_score", "category_order", "category_merge",
            "affine", "numeric", "bin", "formula", "composite",
        }:
            direct = _pointwise_checks(product, uses[key])
        checks[key] = direct
        # Code records its own contributions. Its product hash alone only
        # establishes file identity. A fitted component needs the full input.
        dependency = "code" if kind == "code" else "product"
        for check in direct:
            if check.use == dependency:
                uses[check.variable_id].append(check)
    return checks


def verify_inputs(data, catalog, products, requested, *, reread):
    """Original products stay immutable. Only revalidate dependencies on a version change."""
    dependencies = {}
    for variable in requested:
        if variable in products:
            dependencies.update(product_dependencies(products[variable], products, used_only=True))
    if all(p.read_assets_id == data.id for p in dependencies.values()):
        data.check()
        return
    checks = _checks_by_product(dependencies, requested)
    populations = {}
    for key, product in dependencies.items():
        if product.read_assets_id == data.id:
            continue
        expected = {
            d.id
            for d in product.input_definitions
            if d.derivation or any(b.source.source != "uploaded" for b in d.bindings)
        }
        if expected - {c.variable_id for c in product.input_checks}:
            raise ConflictError(f"{key} 没有足够的输入依据来核对新版资料。原结果仍可查阅。")
        for check in checks[key]:
            identity = check.variable_id
            if check.use == "unused":
                continue
            if check.use == "product":
                parent = products.get(identity)
                if parent is None or check.sha256 != product_sha256(
                    parent.model_dump(mode="json")
                ):
                    raise ConflictError(f"无法核对用于加工的原产物 {identity}。")
                continue
            if check.use == "matching":
                if check.sha256 != _links(data, check.scope, check.objects):
                    raise ConflictError("用于确定估计样本的配对已变，请重新核对成员。")
                continue
            query = ExplorationQuery(variables=[identity], **check.scope)
            keys = None
            if identity in products and (check.objects or check.records):
                keys = frozenset(check.objects)
                if check.records:
                    keys = keys.union(
                        r.object_key for r in _selected_rows(products[identity].observations, check)
                    )
            entry = query.model_dump_json(), keys
            if entry not in populations:
                populations[entry] = reread(
                    data, catalog, query, products=products, object_keys=keys
                )
            current = populations[entry]
            if check.definition_sha256 != product_sha256(
                declaration(current.variables[0].measurement)
            ):
                raise ConflictError(f"{identity} 的来源定义或类别已变，请核对后重新加工。")
            if check.sha256 != _fingerprint(current.observations, check, current.topology):
                raise ConflictError(
                    f"{identity} 用于加工的记录、数值、分类路径或候选范围已变。"
                    "原结果仍可查阅，如要采用新版资料，请重新加工。"
                )
    data.check()
