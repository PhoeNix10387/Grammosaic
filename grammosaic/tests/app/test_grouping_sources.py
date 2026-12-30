"""A change of classification keeps each WALS description and its observed order."""

from collections import Counter, defaultdict

import pytest
from research_methods import WeightedContingency
from research_methods.contributions import allocate_contributions

from grammosaic.research.sample_diagnosis import diagnose_sample
from grammosaic.research.sample_filters import AuditQuery
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study


def test_same_descriptions_contribute_once_to_each_classification(foundation_app):
    client, service = foundation_app
    study, root, owner, materials = setup_study(client, service, ["wals:81A"])
    column = materials["wals:81A"]["id"]
    response = client.post(
        root + "/samples/form",
        json={"mode": "freeze", "uses": [dict(label="Order", material_ids=[column])]},
    )
    response.raise_for_status()
    ref = response.json()["joint"]["sample_ref"]
    query = AuditQuery(
        sample_ref=ref, audit=dict(base="joint", outcome=column, by=["wals_parent_id"])
    )
    mounted = diagnose_sample(service, owner, study, query, mount=True)
    assert mounted["glottolog_source"]["snapshot"].startswith("03d53ff")
    rows = mounted["rows"]
    assert len(rows) == len({r["language_key"] for r in rows}) == 1376
    assert {r["outcome"] for r in rows if r["glottocode"] == "nuuc1236"} == {"81A-3", "81A-7"}
    assert sum(r["outcome"] == "81A-7" for r in rows) == 189

    named = [r for r in rows if r["outcome"] != "81A-7" and r["groups"]["wals_family"] != "other"]
    assert len(named) == 1186
    assert sum(not r["classification_path"] for r in named) == 10
    assert [r["glottolog_pseudo_root_id"] for r in named if r["glottolog_pseudo_root_id"]] == [
        "book1242"
    ]
    # Restrict only this comparison. One record in a sample need not be an isolate.
    votes = defaultdict(Counter)
    target = "81A-1"
    for row in named:
        votes[row["groups"]["wals_family"]][row["outcome"]] += 1
    assert len(votes) == 182
    assert sum(2 * counts[target] > counts.total() for counts in votes.values()) == 116
    assert sum(2 * counts[target] == counts.total() for counts in votes.values()) == 3
    leaders = [
        [code for code, n in counts.items() if n == max(counts.values())]
        for counts in votes.values()
    ]
    assert leaders.count([target]) == 117 and sum(len(top) > 1 for top in leaders) == 5

    singletons = [r for r in named if votes[r["groups"]["wals_family"]].total() == 1]
    assert len(singletons) == 102
    assert (
        sum(
            bool(r["classification_path"]) and r["classification_path"][0]["level"] == "language"
            for r in singletons
        )
        == 49
    )
    fixed = [r for r in named if r["classification_path"] and not r["glottolog_pseudo_root_id"]]
    assert len(fixed) == 1175 and sum(r["outcome"] == target for r in fixed) == 560
    assert all(r["classification_path"][0]["pseudo_root"] is False for r in fixed)
    assert Counter(r["classification_path"][-1]["level"] for r in fixed) == {
        "language": 1139,
        "dialect": 16,
        "family": 20,
    }
    assert len({(r["groups"]["wals_genus"], r["groups"]["wals_parent_id"]) for r in fixed}) == 443
    for field, groups, zeros, mean in [
        ("wals_parent_id", 443, 180, 56.64),
        ("wals_family", 180, 50, 65.05),
        ("family_root", 223, 64, 66.35),
    ]:
        frame = [
            dict(unit_key=r["language_key"], group=r["groups"][field], value=r["outcome"])
            for r in fixed
        ]
        members = allocate_contributions(frame, unit="group")["members"]
        table = WeightedContingency((r["group"], r["value"], r["weight"]) for r in members)
        assert len(table.row_totals) == groups
        assert round(100 * table.column_totals[target] / table.total, 2) == mean
        assert sum(not table.indices(row=g, column=target) for g in table.row_totals) == zeros
        for group in table.row_totals:
            indices = table.indices(row=group)
            for i in indices:
                assert members[i]["unit_key"] == fixed[i]["language_key"]
                assert members[i]["weight"] == pytest.approx(1 / len(indices))


def test_root_flags_follow_actual_nodes_after_union_and_restriction():
    from types import SimpleNamespace

    from grammosaic.data.exploration.list_membership import topology_for_objects
    from grammosaic.data.exploration.types import ExplorationClassificationTopology
    from grammosaic.data.samples.classification_topology import classification_closure
    from grammosaic.research.material_description import _topology as combine

    nodes = {
        "special": dict(level="family", ancestors=[]),
        "entry": dict(level="language", ancestors=["special"]),
        "single": dict(level="language", ancestors=[]),
    }

    def population(code):
        closure = classification_closure(
            nodes, {code: dict(object_key=code, glottocode=code)}, pseudo_roots={"special"}
        )
        return SimpleNamespace(
            topology=ExplorationClassificationTopology(
                read_assets_id="fixture",
                glottolog_source=None,
                glottolog_table_content_id=None,
                **closure,
            )
        )

    merged = combine([population("single"), population("entry")])
    assert {n.glottocode: n.pseudo_root for n in merged.nodes} == {
        "single": False,
        "special": True,
        "entry": None,
    }
    assert topology_for_objects(merged, {"single"}) == population("single").topology
    assert topology_for_objects(merged, {"entry"}) == population("entry").topology
