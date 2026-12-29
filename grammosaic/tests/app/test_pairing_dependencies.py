"""Portable direct evidence for a frozen correspondence and its selected relationships."""

from functools import cache
from types import SimpleNamespace

import pytest
from research_data.preprocessing import edge, glottolog

from grammosaic.data.exploration.sampling import select_population_sample
from grammosaic.errors import ConflictError
from grammosaic.research.common_samples import materialize
from grammosaic.research.exploration_inputs import exploration_inputs
from grammosaic.research.material_description import read_material_population
from grammosaic.research.objects import ResearchExplorationQuery
from grammosaic.research.pairing_review import PairingReview, read_pairing
from grammosaic.research.pairing_scenarios import evaluate_scenario
from grammosaic.research.relationship_inputs import mount_relationships
from grammosaic.storage.workspace import SampleFormationPage
from tests.fixtures.data import code_foundation as sources
from tests.fixtures.research_journey import journey as journey

S1 = "dplace:sample:s1"
S3 = "dplace:sample:s3"
L1 = "grambank:l1"
L2 = "grambank:l2"


@pytest.fixture(scope="module")
def installation(tmp_path_factory):
    @cache
    def prepare(change):
        cldf, tree, classify = sources.cldf, edge.prepare, glottolog.prepare

        def write(path, tables):
            if change == "unrelated" and path.name == "native-wals":
                tables["parameters.csv"][1][0][2] = "Unrelated change"
            if path.name == "native-grambank" and change == "candidate":
                tables["languages.csv"][1].append(
                    ["l5", "Farther alternative", "lang0001", "language", 30, 30]
                )
            if path.name == "native-dplace":
                if change == "site":
                    tables["societies.csv"][1][0][5] = 3
                if change == "additional":
                    tables["societies.csv"][1].append(
                        ["s7", "New", "society", "sample", "lang0004", 4, 4, "xd7", ""]
                    )
                    tables["data.csv"][1].append(["x7", "s7", "X1", "7", ""])
            return cldf(path, tables)

        def phylogeny(path, output):
            if change == "branch":
                path.write_text(path.read_text().replace("(1:1,", "(1:2,"))
            return tree(path, output)

        def hierarchy(path, output):
            if change == "classification":
                root = path / "languoids/tree"
                (root / "fami0001/lang0001").rename(root / "lang0001")
            return classify(path, output)

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(sources, "cldf", write)
            patch.setattr(edge, "prepare", phylogeny)
            patch.setattr(glottolog, "prepare", hierarchy)
            return sources.make_sources(tmp_path_factory.mktemp(change))

    return prepare


@pytest.fixture
def code_foundation(installation):
    return installation("original")


@pytest.fixture
def frozen(journey):
    f = journey
    refs = [
        {"id": k, "sha256": f.variables.cards[k]["sha256"]} for k in ("grambank:Y1", "dplace:X1")
    ]
    state = f.a.post(f.root + "/bag", json={"variables": refs}).raise_for_status().json()
    columns = [m["id"] for m in state["materials"]]
    sample = (
        f.a.post(
            f.root + "/samples/form",
            json={
                "mode": "freeze",
                "uses": [{"label": "paired", "material_ids": columns}],
            },
        )
        .raise_for_status()
        .json()["joint"]
    )
    f.args = f.service, f.owner, state["id"]
    f.ref = sample["sample_ref"]
    f.mount = SimpleNamespace(sample_ref=f.ref, scenario_ref=None, column_id=None)

    def reuse(assets, catalog, scenario=None):
        request = ResearchExplorationQuery(
            variables=columns, pairing_from={"sample_ref": f.ref, "scenario_ref": scenario}
        )
        with f.service.database.session() as session:
            inputs = exploration_inputs(session, state["id"], state, request)
        pop = read_material_population(assets, catalog, request, inputs, {})
        return select_population_sample(assets, pop, pop.observations, columns)

    f.reuse = reuse
    return f


def evidence(f, society):
    return read_pairing(
        *f.args,
        PairingReview(
            sample_ref=f.ref,
            view="evidence",
            society_key=society,
        ),
    )


def reassign(f):
    return evaluate_scenario(
        *f.args,
        dict(
            sample_ref=f.ref,
            changes=[dict(society_key=S1, language_key=L2, basis="Check a different assignment")],
        ),
    )


def test_changed_release_preserves_human_choice_and_reweights_repeated_language(
    frozen, installation, monkeypatch
):
    f = frozen
    new = installation("unrelated")
    assert new[0].id != f.assets.id
    original = mount_relationships(*f.args, f.assets, f.mount)
    monkeypatch.setattr(f.service, "exploration_assets", lambda: new[0])
    current = mount_relationships(*f.args, new[0], f.mount)
    assert current["members"] == original["members"]
    assert current["read_assets_id"] == f.assets.id
    assert current["relationship_assets_id"] == new[0].id
    assert evidence(f, S1)["chosen_language"]["object_id"] == L1
    alternative = reassign(f)
    sample = f.reuse(*new, scenario=alternative["scenario_ref"])
    assert {
        m["society_key"]: m["weight"] for m in sample["members"] if m["language_key"] == L2
    } == {S1: 0.5, S3: 0.5}
    assert evidence(f, S1)["sample_member"]["language_key"] == L1


@pytest.mark.parametrize("change", ["classification", "site", "candidate"])
def test_changed_evidence_blocks_only_affected_societies(frozen, installation, monkeypatch, change):
    f = frozen
    new = installation(change)
    assert new[0].id != f.assets.id
    monkeypatch.setattr(f.service, "exploration_assets", lambda: new[0])
    assert evidence(f, S3)["chosen_language"]["object_id"] == L2
    if change == "candidate":
        profile = new[0].connections.decisions("grambank", "sample")
        assert (
            next(
                m["language_object_id"] for m in profile["matches"] if m["society_object_id"] == S1
            )
            == L1
        )
        # Rejected alternatives are not inputs to the retained members' root paths.
        assert len(mount_relationships(*f.args, new[0], f.mount)["members"]) == 4
    else:
        with pytest.raises(ConflictError):
            mount_relationships(*f.args, new[0], f.mount)
    with pytest.raises(ConflictError):
        evidence(f, S1)
    with pytest.raises(ConflictError):
        reassign(f)
    with pytest.raises(ConflictError):
        f.reuse(*new)
    assert len(materialize(*f.args, f.ref)["members"]) == 4


def test_changed_branch_blocks_tree_mount_but_not_correspondence(frozen, installation):
    assets, catalog = installation("branch")
    assert len(frozen.reuse(assets, catalog)["members"]) == 4
    with pytest.raises(ConflictError, match="谱系"):
        mount_relationships(*frozen.args, assets, frozen.mount)


def test_new_society_does_not_acquire_a_frozen_decision(frozen, installation):
    sample = frozen.reuse(*installation("additional"))
    assert sample["matching"]["outside_table"] == 1
    assert len(sample["members"]) == 4


def test_incomplete_index_never_substitutes_current_names(frozen, installation):
    f = frozen
    with f.service.database.session() as session:
        session.delete(
            session.get(
                SampleFormationPage,
                (
                    f.research["id"],
                    f.ref,
                    "relationship_dependencies",
                    "",
                    0,
                ),
            )
        )
        session.commit()
    assert len(f.reuse(*installation("original"))["members"]) == 4
    with pytest.raises(ConflictError, match="evidence"):
        f.reuse(*installation("unrelated"))
    assert len(materialize(*f.args, f.ref)["members"]) == 4
