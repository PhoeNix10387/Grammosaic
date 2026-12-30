"""Cross-release checks should follow the operation's scientific inputs."""

import json
from functools import cache

import pytest
from research_data.preprocessing import glottolog

from grammosaic.data.exploration.code_measurements import build_code_measurement
from grammosaic.data.exploration.list_membership import restrict_to_list
from grammosaic.data.exploration.reader import read_observations
from grammosaic.data.exploration.sampling import select_population_sample
from grammosaic.data.exploration.transforms import execute_transform
from grammosaic.data.exploration.types import ListMember
from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.research.code_inputs import MaterialsInput, resolve_files
from grammosaic.research.exploration_inputs import exploration_inputs
from grammosaic.research.material_description import read_material_population
from grammosaic.research.objects import ResearchExplorationQuery
from tests.fixtures.data import code_foundation as sources
from tests.fixtures.data.code_measurements import build, declaration, frozen
from tests.fixtures.parallel_materials import adopt
from tests.fixtures.research_journey import journey as journey
from tests.fixtures.workspace import op


@pytest.fixture(scope="module")
def release(tmp_path_factory):
    """Rebuild complete independent installations, including their association tables."""

    @cache
    def prepare(change, *, next_release=False):
        cldf = sources.cldf
        classify = glottolog.prepare

        def write(path, tables):
            if path.name == "native-wals" and change == "unrelated":
                tables["parameters.csv"][1][0][2] = "Revised definition of Y3"
            if path.name == "native-dplace":
                if change == "object_order":
                    societies = tables["societies.csv"][1]
                    societies[0], societies[2] = societies[2], societies[0]
                if change in {"repeat", "repeat_swapped", "renumber"}:
                    records = tables["data.csv"][1]
                    if change != "renumber":
                        records[2][1] = records[0][1]
                    if change != "repeat":
                        records[0], records[2] = records[2], records[0]
                if change == "value":
                    tables["data.csv"][1][0][3] = "13.5"
                if change == "other_column":
                    tables["data.csv"][1][1][3] = "19"
                if change == "definition":
                    tables["variables.csv"][1][0][2] = "Another meaning of X1"
                if change == "pair":
                    tables["societies.csv"][1][0][4] = "lang0002"
                if change == "new_candidate":
                    societies = tables["societies.csv"][1]
                    societies.append(
                        ["s7", "New", "society", "sample", "lang0004", 5, 5, "xd7", ""]
                    )
                    tables["data.csv"][1].append(["x7", "s7", "X1", "7", ""])
            result = cldf(path, tables)
            if path.name == "native-dplace" and next_release:
                (path / "provenance.json").write_text(json.dumps({"commit": "synthetic-next"}))
            return result

        def tree(path, output):
            if change == "classification":
                root = path / "languoids/tree"
                (root / "fami0001/lang0001").rename(root / "lang0001")
            family = path / "languoids/tree/fami0001"
            if change == "branch":
                branch = family / "bran0001"
                branch.mkdir()
                (branch / "md.ini").write_text("[core]\nname = Branch\nlevel = family\n")
                (family / "lang0001").rename(branch / "lang0001")
            if change == "level":
                node = family / "lang0001/md.ini"
                node.write_text(node.read_text().replace("level = language", "level = dialect"))
            return classify(path, output)

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(sources, "cldf", write)
            patch.setattr(glottolog, "prepare", tree)
            return sources.make_sources(tmp_path_factory.mktemp(change))

    return prepare


@pytest.fixture
def code_foundation(release):
    return release("original")


def _products(installation, *ids, **scope):
    population = read_observations(*installation, {"variables": list(ids), **scope})
    data = declaration(population, input_variable_ids=list(ids))
    for value in data["values"]:
        value["sources"] = [
            {"file": "materials.json", "variable_id": vid, "observation_ids": ["x2"]}
            for vid in ids[1:]
        ]
    original = build(data, population)
    products = {original.variable_id: original}
    plus = execute_transform(
        *installation,
        {
            "input_variable_ids": [original.variable_id],
            "output_variable_id": "derived:plus",
            "method": {"kind": "affine", "offset": 5, "unit": "score"},
        },
        products=products,
    )
    products[plus.variable_id] = plus
    return products


def _read(installation, products):
    result = read_observations(*installation, {"variables": ["derived:plus"]}, products=products)
    return [(r.object_key, r.value) for r in result.observations]


@pytest.mark.parametrize("change", ["identical", "unrelated", "other_column"])
def test_unrelated_public_updates_preserve_saved_calculation(release, code_foundation, change):
    updated = release(change)
    assert (updated[0].id == code_foundation[0].id) == (change == "identical")
    products = _products(code_foundation, "dplace:X1")
    expected = [(f"dplace:sample:s{i}", i + 4) for i in range(1, 6)]
    assert _read(code_foundation, products) == expected
    assert _read(updated, _products(updated, "dplace:X1")) == expected
    assert _read(updated, products) == expected
    assert all(p.read_assets_id == code_foundation[0].id for p in products.values())


@pytest.mark.parametrize("change", ["definition", "value", "new_candidate"])
def test_derived_chain_checks_original_inputs_and_full_domain(release, code_foundation, change):
    products = _products(code_foundation, "dplace:X1")
    updated = release(change)
    with pytest.raises((ConflictError, InvalidInputError)):
        _read(updated, products)
    assert len(_read(code_foundation, products)) == 5


def test_explicit_non_anchor_contribution_is_also_a_dependency(release, code_foundation):
    products = _products(code_foundation, "dplace:X1", "dplace:X2")
    assert len(_read(code_foundation, products)) == 5
    with pytest.raises((ConflictError, InvalidInputError)):
        _read(release("other_column"), products)


def test_new_candidate_enters_rule_but_not_fixed_list(release, code_foundation):
    query = {"variables": ["dplace:X1"]}
    old = read_observations(*code_foundation, query)
    members = [
        ListMember(label=r.object_id, language_keys=[], society_key=r.object_key)
        for r in old.observations
    ]
    updated = release("new_candidate")
    fresh = read_observations(*updated, query)
    fixed = restrict_to_list(updated[0], fresh, "list:first", "Original", members)
    keys = {r.object_key for r in fixed.observations}
    assert keys == {m.society_key for m in members}
    assert {r.object_key for r in fresh.observations} - keys == {"dplace:sample:s7"}
    assert fixed.member_list.matched == 5


def test_classification_affects_family_scoped_language_measurement(release, code_foundation):
    updated = release("classification")
    scope = {"family_roots": ["fami0001"]}
    products = _products(code_foundation, "grambank:Y1", **scope)
    assert len(_read(code_foundation, products)) == 4
    new_rows = read_observations(*updated, {"variables": ["grambank:Y1"], **scope})
    assert len(new_rows.observations) == 3
    with pytest.raises((ConflictError, InvalidInputError)):
        _read(updated, products)


@pytest.mark.parametrize("change", ["unrelated", "pair"])
def test_reusing_a_saved_correspondence_checks_the_selected_links(journey, release, change):
    f = journey
    refs = [
        {"id": k, "sha256": f.variables.cards[k]["sha256"]} for k in ("grambank:Y1", "dplace:X1")
    ]
    state = f.a.post(f.root + "/bag", json={"variables": refs}).raise_for_status().json()
    columns = [m["id"] for m in state["materials"]]
    response = f.a.post(
        f.root + "/samples/form",
        json={"mode": "freeze", "uses": [{"label": "pairs", "material_ids": columns}]},
    )
    sample = response.raise_for_status().json()["joint"]
    request = ResearchExplorationQuery(
        variables=columns, pairing_from={"sample_ref": sample["sample_ref"]}
    )
    with f.service.database.session() as session:
        inputs = exploration_inputs(session, state["id"], state, request)

    def links(installation):
        pop = read_material_population(*installation, request, inputs, {})
        result = select_population_sample(installation[0], pop, pop.observations, columns)
        return [(r["society_key"], r["language_key"], r["weight"]) for r in result["members"]]

    old = links((f.assets, f.variables))
    assert len(old) == 4
    updated = release(change)
    profile = updated[0].connections.decisions("grambank", "sample")
    current = {m["society_object_id"]: m["language_object_id"] for m in profile["matches"]}
    frozen = {k: v["language_key"] for k, v in inputs.pairing.decisions.items()}
    assert (current != frozen) == (change == "pair")
    if change == "pair":
        with pytest.raises((ConflictError, InvalidInputError)):
            links(updated)
    else:
        assert links(updated) == old


def test_saved_public_definition_cannot_mask_different_meaning(code_foundation, release):
    query = {"variables": ["dplace:X1"]}
    saved = read_observations(*code_foundation, query).variables[0].measurement
    with pytest.raises(ConflictError, match="来源定义"):
        read_observations(*release("definition"), query, measurement_definitions={saved.id: saved})


@pytest.mark.parametrize("change", ["other_column", "value", "definition"])
def test_saved_material_binds_the_new_read_at_mount_and_transform(
    journey, release, change, tmp_path, monkeypatch
):
    f = journey
    material = adopt(f, "dplace:X1")
    _, catalog = release(change, next_release=True)
    old_card = material["measurement"]
    assert old_card["sha256"] != catalog.cards[old_card["id"]]["sha256"]
    monkeypatch.setattr(f.service, "evidence", catalog)
    ids = [material["id"]]
    files = [MaterialsInput(name="input", kind="materials", material_ids=ids)]
    folder = tmp_path / "work"

    def mount():
        resolve_files(f.service, f.owner, f.research["id"], files, folder)
        return json.loads((folder / "input").read_text())["observations"]

    command = op(
        input_variable_ids=ids, method={"kind": "affine", "offset": 5, "unit": "score"}
    )
    result = f.a.post(f.root + "/materials/transform", json=command)
    if change == "definition":
        with pytest.raises(ConflictError, match="来源定义"):
            mount()
        assert result.status_code == 409 and "来源定义" in result.text
        assert not f.a.get(f.root).json()["products"]
    else:
        assert result.status_code == 200, result.text
        expected = 13.5 if change == "value" else 12.5
        assert float(mount()[0]["raw_value"]) == expected
        product = result.json()["product"]["measurement"]["id"]
        saved = f.a.get(f.root + "/transforms/" + product).raise_for_status().json()
        assert saved["observations"][0]["value"] == expected + 5
    assert f.a.get(f.root).json()["materials"][0] == material


def test_changed_snapshot_can_be_used_as_new_child_without_rewriting_parents(
    code_foundation, release
):
    products = _products(code_foundation, "dplace:X1")
    originals = {key: p.model_dump_json() for key, p in products.items()}
    new = release("unrelated")
    child = execute_transform(
        *new,
        {
            "input_variable_ids": ["derived:plus"],
            "output_variable_id": "derived:next",
            "method": {"kind": "affine", "offset": -1, "unit": "score"},
        },
        products=products,
    )
    assert originals == {key: p.model_dump_json() for key, p in products.items()}
    assert child.read_assets_id == new[0].id
    products[child.variable_id] = child
    query = {"variables": [child.variable_id]}
    rows = read_observations(*new, query, products=products).observations
    assert [r.value for r in rows] == [4, 5, 6, 7, 8]
    with pytest.raises(ConflictError, match="dplace:X1"):
        read_observations(*release("value"), query, products=products)
    products["derived:plus"].observations[0].raw_value = 22
    with pytest.raises(ValueError, match="input snapshot"):
        read_observations(*new, query, products=products)


@pytest.mark.parametrize("contribution", ["unused", "table", "unspecified"])
def test_named_companion_input_distinguishes_declared_unused_from_unknown(
    code_foundation, release, contribution
):
    ids = ["dplace:X1", "dplace:X2"]
    pop = read_observations(*code_foundation, {"variables": ids})
    d = declaration(pop, input_variable_ids=ids)
    if contribution != "unspecified":
        for value in d["values"]:
            value["sources"] = [
                {"file": "materials.json", "variable_id": ids[1], "scope": contribution}
            ]
    product = build(d, pop)

    def reopen():
        return read_observations(
            *release("other_column"),
            {"variables": [product.variable_id]},
            products={product.variable_id: product},
        )

    if contribution == "unused":
        assert len(reopen().observations) == 5
    else:
        with pytest.raises(ConflictError, match="dplace:X2"):
            reopen()


def test_fixed_script_input_does_not_absorb_new_members(release, code_foundation):
    data, catalog = code_foundation
    pop = read_observations(data, catalog, {"variables": ["dplace:X1"]})
    selected = pop.observations[:2]
    members = [
        ListMember(label=r.object_id, language_keys=[], society_key=r.object_key) for r in selected
    ]
    fixed = restrict_to_list(data, pop, "list:1", "Fixed", members)
    product = build(declaration(fixed, input_variable_ids=["dplace:X1"]), fixed)
    query = {"variables": [product.variable_id]}
    products = {product.variable_id: product}
    result = read_observations(*release("new_candidate"), query, products=products)
    assert [r.object_key for r in result.observations if r.status == "usable"] == [
        r.object_key for r in selected
    ]
    assert all(
        r.outside_measurement_scope
        for r in result.observations
        if r.object_key not in {r.object_key for r in selected}
    )
    with pytest.raises(ConflictError, match="dplace:X1"):
        read_observations(*release("value"), query, products=products)


def test_reduction_checks_selection_even_if_not_a_feature(code_foundation, release):
    from grammosaic.data.exploration.reductions import component_product, fit_reduction

    ids = ["dplace:X1", "dplace:Xcat"]
    fit = fit_reduction(
        *code_foundation,
        {
            "input_variable_ids": ids,
            "method": {"kind": "reduction", "algorithm": "famd"},
            "scope": {
                "variables": ids,
                "sample_variables": [*ids, "grambank:Y1"],
                "society_collection_id": "sample",
            },
            "estimation_basis": "common_sample",
        },
        calculation_id="reduction",
    )
    product = component_product(fit, 1, "derived:component")
    query = {"variables": [product.variable_id]}
    products = {product.variable_id: product}
    assert fit.estimation_members and fit.application_members
    assert read_observations(*release("unrelated"), query, products=products).observations
    with pytest.raises(ConflictError, match="配对|dplace:X"):
        read_observations(*release("pair"), query, products=products)


def _pointwise(code_foundation):
    return execute_transform(
        *code_foundation,
        {
            "input_variable_ids": ["dplace:X1"],
            "output_variable_id": "derived:fixed",
            "method": {"kind": "affine", "offset": 3, "unit": "score"},
        },
    )


@pytest.mark.parametrize(
    "before,after,field,expected",
    [
        ("original", "renumber", "ordinal", (1, 3)),
        ("repeat", "repeat_swapped", "raw_value", (12.5, 3)),
        ("original", "object_order", "difference_from_first", (0, 9.5)),
    ],
)
def test_code_can_use_the_source_position_or_first_observation(
    release, before, after, field, expected
):
    old, new = release(before), release(after)

    def first(installation):
        pop = read_observations(*installation, {"variables": ["dplace:X1"]})
        rows = {}
        for row in pop.observations:
            rows.setdefault(row.object_key, row)
        output = declaration(pop, input_variable_ids=["dplace:X1"])
        for item in output["values"]:
            row = rows[item["object_key"]]
            if not row.value_present:
                item.update(value=None, reason="No recorded observation")
            elif field == "difference_from_first":
                item["value"] = float(row.raw_value) - float(pop.observations[0].raw_value)
            else:
                item["value"] = float(getattr(row, field))
        return build(output, pop)

    def read(installation, product):
        result = read_observations(
            *installation,
            {"variables": [product.variable_id]},
            products={product.variable_id: product},
        )
        return next(r.value for r in result.observations if r.object_key == "dplace:sample:s1")

    saved = first(old)
    assert (read(old, saved), read(new, first(new))) == expected
    with pytest.raises(ConflictError, match="dplace:X1"):
        read(new, saved)
    assert read(old, saved) == expected[0]


def test_row_positions_do_not_invalidate_pointwise_arithmetic(code_foundation, release):
    product = _pointwise(code_foundation)
    current = read_observations(
        *release("renumber"),
        {"variables": [product.variable_id]},
        products={product.variable_id: product},
    )
    assert {r.object_id: r.value for r in current.observations} == {
        "s1": 15.5, "s2": None, "s3": 6, "s4": 7, "s5": 8
    }


def test_pointwise_value_uses_current_geography_but_preserves_original_evidence(
    code_foundation, release
):
    original = _pointwise(code_foundation)
    before = original.model_dump_json()
    updated = release("pair")
    result = read_observations(
        *updated, {"variables": [original.variable_id]}, products={original.variable_id: original}
    )
    key = "dplace:sample:s1"
    row = next(r for r in result.observations if r.object_key == key)
    assert row.glottocode == "lang0002"
    assert row.value == 15.5
    assert row.raw_record["inputs"]["dplace:X1"][0]["glottocode"] == "lang0001"
    assert original.model_dump_json() == before


def test_script_using_projected_parent_sees_current_group_and_leaves_history_intact(
    code_foundation, release
):
    parent = _pointwise(code_foundation)
    parents = {parent.variable_id: parent}

    def group(installation):
        pop = read_observations(
            *installation, {"variables": [parent.variable_id]}, products=parents
        )
        data = declaration(
            pop,
            input_variable_ids=[parent.variable_id],
            values=[
                {"object_key": r.object_key, "value": int(r.glottocode == "lang0001")}
                for r in pop.observations
            ],
        )
        return build_code_measurement(
            data,
            {"materials.json": frozen(pop)},
            variable_id="derived:group",
            run_id="group",
            artifact_name="groups.json",
            artifact_sha256="c" * 64,
            product_sources={parent.variable_id: parent.source_variable_ids},
        )

    def first(installation, child):
        pop = read_observations(
            *installation,
            {"variables": [child.variable_id]},
            products={**parents, child.variable_id: child},
        )
        return next(r.value for r in pop.observations if r.object_key == "dplace:sample:s1")

    old = group(code_foundation)
    saved = old.model_dump_json()
    assert first(release("unrelated"), old) == 1
    changed = release("pair")
    assert first(changed, group(changed)) == 0
    with pytest.raises(ConflictError, match="derived:fixed"):
        first(changed, old)
    assert first(code_foundation, old) == 1
    assert old.model_dump_json() == saved


@pytest.mark.parametrize(
    ("scope", "member", "sensitive"),
    [
        ("unused", None, False),
        ("records", "s2", False),
        ("records", "s1", True),
        ("table", None, True),
    ],
)
def test_script_only_checks_projected_rows_within_the_contribution(
    code_foundation, release, scope, member, sensitive
):
    parent = _pointwise(code_foundation)
    anchor = "grambank:Y1"
    parents = {parent.variable_id: parent}
    ids = [anchor, parent.variable_id]
    pop = read_observations(*code_foundation, {"variables": ids}, products=parents)
    contribution = dict(file="materials.json", variable_id=parent.variable_id, scope=scope)
    if member:
        contribution["object_keys"] = [f"dplace:sample:{member}"]
    child = build_code_measurement(
        declaration(
            pop,
            input_variable_ids=ids,
            values=[
                dict(object_key=r.object_key, value=1, sources=[contribution])
                for r in pop.observations
                if r.variable_id == anchor
            ],
        ),
        {"materials.json": frozen(pop)},
        variable_id="derived:context",
        run_id="context",
        artifact_name="context.json",
        artifact_sha256="f" * 64,
        product_sources={parent.variable_id: parent.source_variable_ids},
    )

    def reopen(installation):
        return read_observations(
            *installation,
            {"variables": [child.variable_id]},
            products={**parents, child.variable_id: child},
        ).observations

    assert reopen(release("unrelated"))
    if sensitive:
        with pytest.raises(ConflictError, match="derived:fixed"):
            reopen(release("pair"))
    else:
        assert reopen(release("pair")) == reopen(code_foundation)
    if scope == "unused":
        # An unused companion does not make its own data a condition on this result.
        # Requesting that same parent explicitly must still detect a changed raw value.
        changed = release("value")
        assert reopen(changed) == reopen(code_foundation)
        with pytest.raises(ConflictError, match="dplace:X1"):
            read_observations(
                *changed,
                {"variables": [child.variable_id, parent.variable_id]},
                products={**parents, child.variable_id: child},
            )


@pytest.mark.parametrize("change", ["branch", "level"])
def test_script_compares_mounted_paths_within_the_same_family(release, code_foundation, change):
    updated = release(change)
    key = "grambank:Y1"

    def measure(installation, *, fixed=False):
        pop = read_observations(*installation, {"variables": [key]})
        if fixed:
            member = ListMember(label="L2", language_keys=["grambank:l2"], society_key=None)
            pop = restrict_to_list(installation[0], pop, "list:2", "L2", [member])
        nodes = {n.id: n for n in pop.topology.nodes}
        values = []
        for language in pop.topology.languages:
            node = nodes[language.node_id]
            score = int(node.level == "language")
            while node.parent_id:
                node = nodes[node.parent_id]
                score += 1
            values.append(dict(object_key=language.object_key, value=score))
        return pop, build(declaration(pop, values=values), pop)

    def read(installation, product):
        result = read_observations(
            *installation,
            {"variables": [product.variable_id]},
            products={product.variable_id: product},
        )
        return {r.object_key: r.value for r in result.observations if r.status == "usable"}

    before, saved = measure(code_foundation)
    after, fresh = measure(updated)
    assert before.observations == after.observations
    assert read(code_foundation, saved)["grambank:l1"] != read(updated, fresh)["grambank:l1"]
    with pytest.raises(ConflictError, match=key):
        read(updated, saved)
    _, fixed = measure(code_foundation, fixed=True)
    assert read(updated, fixed) == {"grambank:l2": 2}
    # A society may have the same Glottocode, but its file contains no language tree.
    society = _products(code_foundation, "dplace:X1")
    assert _read(updated, society) == _read(code_foundation, society)


def _script_using(installation, parents, column, subject, *, selector="object_keys", omit=False):
    anchor = "grambank:Y1"
    ids = [anchor, column]
    pop = read_observations(*installation, {"variables": ids}, products=parents)
    chosen = next(r for r in pop.observations if r.variable_id == column and r.object_id == subject)
    record = chosen.object_key if selector == "object_keys" else chosen.observation_id
    use = {"file": "materials.json", "variable_id": column, selector: [record]}
    values = [
        dict(object_key=r.object_key, value=chosen.value or 0, sources=[use])
        for r in pop.observations
        if r.variable_id == anchor
    ]
    if omit:
        del values[-1]["sources"]
    return build_code_measurement(
        declaration(pop, input_variable_ids=ids, values=values),
        {"materials.json": frozen(pop)},
        variable_id="derived:context-" + subject,
        run_id="context",
        artifact_name="context.json",
        artifact_sha256="f" * 64,
        product_sources={key: p.source_variable_ids for key, p in parents.items()},
    )


def _scores(installation, parents, *columns):
    products = {**parents, **{p.variable_id: p for p in columns}}
    result = read_observations(
        *installation, {"variables": [p.variable_id for p in columns]}, products=products
    )
    return [r.value for r in result.observations]


@pytest.mark.parametrize("selector", ["object_keys", "observation_ids"])
def test_only_used_observations_propagate_through_pointwise_chains(
    code_foundation, release, selector
):
    parent = _pointwise(code_foundation)
    parents = {parent.variable_id: parent}
    second = execute_transform(
        *code_foundation,
        dict(
            input_variable_ids=[parent.variable_id],
            output_variable_id="derived:twice",
            method=dict(kind="affine", multiplier=2, unit="score"),
        ),
        products=parents,
    )
    parents[second.variable_id] = second
    key = second.variable_id
    third = _script_using(code_foundation, parents, key, "s3", selector=selector)
    first = _script_using(code_foundation, parents, key, "s1", selector=selector)
    partial = _script_using(code_foundation, parents, key, "s3", selector=selector, omit=True)
    frozen = [p.model_dump_json() for p in parents.values()]
    changed = release("value")
    assert _scores(changed, parents, third) == [12] * 4
    assert _scores(release("new_candidate"), parents, third) == [12] * 4
    for request in [(first,), (partial,), (third, first), (first, third), (third, parent)]:
        with pytest.raises(ConflictError, match="dplace:X1"):
            _scores(changed, parents, *request)
    with pytest.raises(ConflictError, match="dplace:X1"):
        _scores(release("definition"), parents, third)
    assert [p.model_dump_json() for p in parents.values()] == frozen


def test_component_used_once_still_depends_on_its_fitting_sample(code_foundation, release):
    from grammosaic.data.exploration.reductions import component_product, fit_reduction

    fit = fit_reduction(
        *code_foundation,
        dict(
            input_variable_ids=["dplace:X1", "dplace:Xcat"],
            method=dict(kind="reduction", algorithm="famd"),
        ),
        calculation_id="component",
    )
    component = component_product(fit, 1, "derived:component")
    parents = {component.variable_id: component}
    child = _script_using(code_foundation, parents, component.variable_id, "s3")
    assert _scores(release("unrelated"), parents, child)
    with pytest.raises(ConflictError, match="dplace:X1"):
        _scores(release("value"), parents, child)


@pytest.mark.parametrize(
    "method",
    [dict(kind="formula", expression="x1 + x2", unit="score"), dict(kind="composite", mode="sum")],
)
def test_same_object_combination_needs_every_operand(code_foundation, release, method):
    combined = execute_transform(
        *code_foundation,
        dict(
            input_variable_ids=["dplace:X1", "dplace:X2"],
            output_variable_id="derived:sum",
            method=method,
        ),
    )
    # Both objects have one missing operand, on opposite sides of the sum.
    # The script uses the status of s2, whose second input changes.
    parents = {combined.variable_id: combined}
    second = _script_using(code_foundation, parents, combined.variable_id, "s2")
    assert _scores(release("value"), parents, second) == [0] * 4
    with pytest.raises(ConflictError, match="dplace:X2"):
        _scores(release("other_column"), parents, second)


def test_script_parent_is_not_a_pointwise_conversion(code_foundation, release):
    parents = _products(code_foundation, "dplace:X1")
    third = _script_using(code_foundation, parents, "derived:plus", "s3")
    assert _scores(release("unrelated"), parents, third) == [7] * 4
    with pytest.raises(ConflictError, match="dplace:X1"):
        _scores(release("value"), parents, third)
