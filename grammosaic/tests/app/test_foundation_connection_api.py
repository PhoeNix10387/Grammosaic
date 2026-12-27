"""HTTP and assistant read identical saved connections and source readiness."""

from uuid import uuid4

import pytest

from grammosaic.app.assets import DataAssets
from grammosaic.app.storage import ResearchRecord
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.data.sources.foundation import FoundationData
from tests.fixtures.foundation import foundation_app as foundation_app  # noqa: F401


@pytest.mark.parametrize("failed_first", [False, True])
def test_asset_retries_join_a_single_inflight_verification(monkeypatch, failed_first):
    from threading import Event
    from types import SimpleNamespace

    entered, release = Event(), Event()
    entered_count = []
    assets = DataAssets(SimpleNamespace(check=lambda: None))

    def verify():
        entered_count.append(1)
        if failed_first and len(entered_count) == 1:
            raise ValueError("missing installation")
        entered.set()
        assert release.wait(10)
        return {"available": True, "state": "ready"}

    monkeypatch.setattr(assets, "foundation_status", verify)
    try:
        if failed_first:
            assert assets.warmup().exception(timeout=10)
            assert assets.status()["state"] == "failed"
        future = assets.warmup(retry=failed_first)
        assert entered.wait(10)
        for _ in range(3):
            assert assets.warmup(retry=True) is future
            assert assets.status(retry=True)["state"] == "loading"
        release.set()
        assert future.result(timeout=10) == assets.status()
    finally:
        release.set()
        assets.close()
    assert len(entered_count) == 1 + failed_first


def test_http_and_assistant_read_same_saved_connections(foundation_app):
    client, service = foundation_app
    created = client.post("/api/researches", json={"operation_id": str(uuid4())})
    created.raise_for_status()
    research_id = created.json()["id"]
    with service.database.session() as session:
        owner = session.get(ResearchRecord, research_id).owner_id
    tools = ResearchTools(service, service.config)
    context = tools.begin(owner, research_id)

    def read(query):
        response = client.post(f"/api/researches/{research_id}/data-connections/read", json=query)
        response.raise_for_status()
        assistant = tools.call(context, "data.connections", query)
        assert assistant.status == "ok", assistant.model_dump()
        assert assistant.data["value"] == response.json()
        return response.json()

    profiles = read({"kind": "profiles"})
    assert profiles["total"] == len(profiles["items"]) == 14
    from grammosaic.assistant.workflows.tool_feedback import compact
    receipt = tools.call(context, "data.connections", {"kind": "profiles"})
    directory = compact(receipt.model_dump())["data"]["value"]["items"]
    assert [row[:2] for row in directory["rows"]] == [
        [profile["language_source"], profile["collection_id"]] for profile in profiles["items"]
    ]
    query = {"kind": "coverage", "measurement_ids": ["wals:41A", "dplace:B014"],
             "society_collection_id": "dplace-dataset-binford"}
    assert read({**query, "language_source": "wals"}) == read(query)
    mismatch = client.post(f"/api/researches/{research_id}/data-connections/read",
                           json={**query, "language_source": "grambank"})
    assert mismatch.status_code == 422

    assert {p["collection_id"] for p in profiles["items"]} >= {
        "dplace-dataset-binford",
        "dplace-dataset-ccmc",
    }
    matching = read(
        {
            "kind": "matching",
            "language_source": "grambank",
            "society_collection_id": "dplace-dataset-ea",
            "offset": 2,
            "limit": 3,
        }
    )
    connection = service.evidence.foundation.connections
    decisions = connection.decisions("grambank", "dplace-dataset-ea")["matches"]
    assert matching["items"] == decisions[2:5]
    assert matching["total"] == sum(matching["summary"]["states"].values()) == len(decisions)
    assert matching["next_offset"] == 5
    scoped = {
        "kind": "matching",
        "language_source": "grambank",
        "society_collection_id": "dplace-dataset-sccs",
    }
    one = "dplace:dplace-dataset-sccs:SCCS1"
    two = "dplace:dplace-dataset-sccs:SCCS2"
    assert read({**scoped, "object_ids": [one]})["summary"]["states"] == {"matched": 1}
    filtered = read({**scoped, "object_ids": [two, "grambank:juho1239", one], "limit": 1})
    assert filtered["summary"]["states"] == {"matched": 2}
    assert filtered["total"] == 2 and len(filtered["items"]) == 1
    assert filtered["next_offset"] == 1
    invalid = client.post(
        f"/api/researches/{research_id}/data-connections/read",
        json={**scoped, "object_ids": [one, "grambank:does-not-exist"]},
    )
    assert invalid.status_code == 400
    assert "does-not-exist" in invalid.text
    unpaired = read({**scoped, "object_ids": ["grambank:abad1241"]})
    assert unpaired["total"] == 0
    assert unpaired["summary"]["states"] == {}
    assert not unpaired["items"]

    for society, target, relation in (
        ("SCCS2", "juho1239", "exact_glottocode"),
        ("SCCS1", "nama1264", "language_to_dialect"),
    ):
        pair = read({
            "kind": "matching", "language_source": "grambank",
            "society_collection_id": "dplace-dataset-sccs",
            "object_ids": [f"dplace:dplace-dataset-sccs:{society}"],
        })["summary"]["decision_example"]
        assert pair["qualification"] == relation
        assert pair["society"]["name"] and pair["selected_language"]["name"]
        assert pair["selected_language"]["glottocode"] == target
        candidates = read(pair["candidate_read"])["items"]
        selected, = (row for row in candidates if row["selected"])
        assert selected["reason"] == pair["selection_reason"]
        assert selected["candidate_id"] == pair["selected_candidate_id"]

    all_objects = {row["object_id"]: row for row in connection.objects()}
    different = next(
        row
        for row in decisions
        if row["state"] == "matched"
        and all_objects[row["language_object_id"]]["geography"]["area"]
        != all_objects[row["society_object_id"]]["geography"]["area"]
    )
    identities = [different["language_object_id"], different["society_object_id"]]
    objects = read({"kind": "objects", "object_ids": identities})
    assert objects["total"] == 2
    assert {row["object_id"]: row for row in objects["items"]} == {
        identity: all_objects[identity] for identity in identities
    }
    assert len({row["geography"]["area"] for row in objects["items"]}) == 2

    assert all("evidence" not in item for item in objects["items"])
    location = {"kind": "objects", "object_ids": ["dplace:dplace-dataset-ea:Ie26"]}
    detail, = read(location)["items"]
    delivered = compact(tools.call(context, "data.connections", location).model_dump())
    assert delivered["data"]["value"]["items"] == [detail]
    candidates = detail["evidence"]["tied_reference_points"]
    assert {point["reference_id"] for point in candidates} == {"autotyp:848", "autotyp:2391"}
    assert {point["distance_km"] for point in candidates} == {detail["geography"]["distance_km"]}
    assert detail["geography"]["reference_id"] == "autotyp:848"

    roots = read({"kind": "classification", "limit": 3})
    assert roots["items"]
    assert all("source_path" not in row for row in roots["items"])
    classification = read(
        {"kind": "classification", "glottocode": "nama1264", "include_subtree": True}
    )
    subtree = classification["value"]
    assert subtree == read({
        "kind": "classification", "classification_view": "topology", "glottocode": "nama1264",
    })["value"]
    original = connection.classification_subtree("nama1264")
    assert subtree["edges"] == original["edges"]
    selected = next(row for row in original["nodes"] if row["glottocode"] == "nama1264")
    attributes = read({
        "kind": "classification", "classification_view": "attributes", "glottocode": "nama1264",
    })["value"]
    assert attributes == {k: v for k, v in selected.items() if k != "source_path"}
    assert all("sections" not in row for row in subtree["nodes"])
    assert subtree["selected_root_id"] == "nama1264"
    assert any(row["glottocode"] == "nama1264" for row in subtree["nodes"])
    assert all("source_path" not in row for row in subtree["nodes"])
    graft = next(row for row in connection.references() if row["kind"] == "grafted_leaf")
    phylogeny = read({"kind": "phylogeny", "reference_ids": [graft["reference_id"]]})
    node = next(row for row in phylogeny["value"]["nodes"] if row["node_id"] == graft["node_id"])
    assert node["synthetic"] is True
    assert node["parent_id"] == graft["parent_id"]
    assert node["branch_length"] == graft["branch_length"]

    sinitic = read({"kind": "classification", "glottocode": "sini1245", "limit": 1})
    assert sinitic["summary"]["node"]["glottocode"] == "sini1245"
    assert sinitic["total"] == sinitic["summary"]["node"]["child_count"] == 4
    assert sinitic["summary"]["node"]["descendant_counts_by_level"]["language"] == 30
    assert sinitic["items"][0]["parent_id"] == "sini1245"
    assert sinitic["next_offset"] == 1
    for code in ("oldc1244", "midd1344", "lite1248"):
        branch = read({"kind": "classification", "glottocode": code})
        assert branch["summary"]["node"]["glottocode"] == code
        assert all(row["parent_id"] == code for row in branch["items"])

    old_chinese = read(
        {
            "kind": "objects",
            "source": "dplace",
            "source_id": "CARNEIRO4_005",
            "name": "China (Han Dynasty)",
            "glottocode": "oldc1244",
            "glottolog_iso639_3": "och",
            "iso639_3": "och",
        }
    )
    han = "dplace:dplace-dataset-carneiro4:CARNEIRO4_005"
    assert [row["object_id"] for row in old_chinese["items"]] == [han]
    # Replay the arguments emitted in the live historical-language lookup.
    for source in ("grambank", "wals"):
        history = read({"kind": "objects", "source": source, "language_source": source,
                        "glottocode": "midd1344", "limit": 10})
        assert history["total"] == 0
    for code in ("midd1344", "lite1248", "sini1245"):
        empty = read({"kind": "objects", "glottocode": code})
        assert empty["total"] == 0
        assert empty["summary"]["filters"] == {"glottocode": code}

    invalid = client.post(
        f"/api/researches/{research_id}/data-connections/read",
        json={"kind": "profiles", "object_ids": [han]},
    )
    assert invalid.status_code == 422
    assert "Use kind=objects" in invalid.text

    han_features = read({"kind": "object_features", "object_ids": [han], "limit": 2})
    assert han_features["summary"]["object"]["object_id"] == han
    assert han_features["summary"]["feature_counts"] == {
        "observed": 354,
        "usable": 354,
        "multiple_observations": 0,
    }
    assert han_features["items"][0]["measurement_id"] == "dplace:CARNEIRO4_001"
    assert han_features["items"][0]["observations"][0]["raw_value"] == "1"
    assert han_features["next_offset"] == 2

    abipon = {"kind": "object_features", "object_ids": ["grambank:abip1241"], "limit": 2}
    recorded = read(abipon)
    assert recorded["items"][0]["measurement_id"] == "grambank:GB020"
    assert recorded["items"][0]["observations"][0]["raw_value"] == "?"
    assert not recorded["items"][0]["usable"]
    usable = read({**abipon, "usable_only": True})
    assert usable["total"] == recorded["summary"]["feature_counts"]["usable"] < recorded["total"]
    assert usable["items"][0]["measurement_id"] == "grambank:GB021"
    assert all(row["usable"] for row in usable["items"])

    exact_missing = read({**abipon, "measurement_ids": ["grambank:GB020"]})
    missing, = exact_missing["items"][0]["observations"]
    assert missing["value"] is None
    assert missing["raw_value"] == "?"
    assert missing["raw_code"] == ""
    assert missing["raw_record"]["_source_row"] == missing["source_location"]["ordinal"]
    assert exact_missing["summary"]["feature_counts"] == {
        "observed": 1, "usable": 0, "multiple_observations": 0, "absent": 0,
    }

    binford = {
        "kind": "object_features",
        "object_ids": ["dplace:dplace-dataset-binford:B377"],
        "measurement_ids": ["dplace:CARNEIRO4_001", "dplace:B010"],
        "limit": 1,
    }
    absent = read(binford)
    assert absent["total"] == 2
    assert absent["next_offset"] == 1
    assert absent["items"][0]["measurement_id"] == "dplace:CARNEIRO4_001"
    assert absent["items"][0]["observations"] == []
    assert absent["summary"]["feature_counts"] == {
        "observed": 1, "usable": 0, "multiple_observations": 1, "absent": 1,
    }
    multiple = read({**binford, "offset": absent["next_offset"]})
    group, = multiple["items"]
    assert group["measurement_id"] == "dplace:B010"
    assert not group["usable"]
    assert [obs["raw_value"] for obs in group["observations"]] == ["8.9", "18.5", "7.8"]
    assert [obs["raw_record"]["year"] for obs in group["observations"]] == [
        "1898-1909", "1934-1950", "1951-1959",
    ]
    assert len({obs["source_location"]["ordinal"] for obs in group["observations"]}) == 3
    assert read({**binford, "usable_only": True})["total"] == 0

    language = read({
        "kind": "object_features",
        "object_ids": ["grambank:abkh1244"],
        "measurement_ids": ["grambank:GB059"],
    })
    grammar, = language["items"][0]["observations"]
    assert (grammar["observation_id"], grammar["raw_value"]) == ("GB059-abkh1244", "0")
    society = read({
        "kind": "object_features",
        "object_ids": ["dplace:dplace-dataset-ea:Ci12"],
        "measurement_ids": [f"dplace:{variable}" for variable in ("EA043", "EA012", "EA015", "EA027")],
    })
    rows = [item["observations"][0] for item in society["items"]]
    assert [(row["observation_id"], row["raw_code"]) for row in rows] == [
        ("ea-54782", "EA043-1"),
        ("ea-14761", "EA012-8"),
        ("ea-18634", "EA015-6"),
        ("ea-34126", "EA027-NA"),
    ]
    assert rows[-1]["value"] is None


def test_source_warmup_reports_seven_collections_without_old_assets(foundation_app, monkeypatch):
    _, service = foundation_app
    assets = DataAssets(service.evidence.foundation)

    try:
        warmed = assets.warmup().result(timeout=30)
        status = assets.status()
        assert warmed == status
        assert status["available"] is True
        assert status["state"] == "ready"
        assert len(status["collections"]) == 7
        assert {row["id"] for row in status["collections"]} >= {
            "dplace-dataset-binford",
            "dplace-dataset-ccmc",
        }
        assert status["asset_id"] == service.evidence.foundation.id
    finally:
        assets.close()


def test_default_public_source_directory(monkeypatch):
    from grammosaic.config import PROJECT_ROOT, ResourceConfig

    monkeypatch.delenv("GRAMMOSAIC_RESEARCH_DATA_ROOT", raising=False)
    assert ResourceConfig(_env_file=None).research_data_root == PROJECT_ROOT.parent / "research-data"


def test_runtime_uses_configured_foundation_without_legacy_source_paths(
    foundation_app, public_data_root
):
    from grammosaic.data.variables.catalog import FoundationCatalog

    _, service = foundation_app
    assert service.config.research_data_root == public_data_root
    assert isinstance(service.evidence, FoundationCatalog)
    assert service.evidence.cards["grambank:GB059"]
    assets = DataAssets(service.evidence.foundation)
    try:
        assets.warmup().result(timeout=30)
        assert assets.foundation.root == service.config.research_data_root
        assert assets.status()["asset_version"] == "research-data-0.2"
        assert assets.status()["asset_id"] == service.evidence.foundation.id
    finally:
        assets.close()


def test_missing_foundation_never_falls_back_to_legacy_assets(tmp_path):
    import sqlite3
    from contextlib import suppress

    from grammosaic.config import ResourceConfig

    config = ResourceConfig(
        _env_file=None,
        research_data_root=tmp_path / "missing-foundation",
        runtime_root=tmp_path / "runtime",
        data_root=tmp_path / "legacy-data",
    )
    assets = DataAssets(FoundationData(config.research_data_root))
    try:
        future = assets.warmup()
        with suppress(OSError, ValueError, KeyError, sqlite3.Error):
            future.result(timeout=30)
        status = assets.status()
        assert status["state"] == "failed"
        assert status["available"] is False
        assert not config.runtime_root.exists()
        assert not config.data_root.exists()
    finally:
        assets.close()
