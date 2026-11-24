from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create


def test_sample_comparison_http_uses_shared_reader_and_explicit_pairing(clients, monkeypatch):
    from grammosaic.data.exploration.sample_comparison import SampleComparison

    client, _, _ = clients
    rid = create(client)["id"]
    counts = dict(
        candidate_units=1,
        common_units=1,
        language_count=1,
        society_count=0,
        contribution_count=1,
        total_weight=1,
    )
    support = dict(
        read_assets_id="assets",
        model_input_id=None,
        sample_variables=["m"],
        matching=None,
        counts=counts,
    )
    value = SampleComparison(
        read_assets_id="assets",
        basis="language_equal",
        left=support,
        right=support,
        counts=dict(left=1, right=1, shared=1, left_only=0, right_only=0, shared_weight_changes=0),
        shared=[
            dict(
                identity=dict(language_key="l", society_key=None, object_keys=["l"]),
                left_weight=1,
                right_weight=1,
                weight_difference=0,
                left_reasons={},
                right_reasons={},
            )
        ],
        left_only=[],
        right_only=[],
    )
    calls = []

    def read(service, owner, research_id, left, right):
        # The actual shared reader authorizes the research before material reads.
        service.get(owner, research_id)
        calls.append((research_id, left.matching_language_source, right.variables))
        return value

    monkeypatch.setattr("grammosaic.research.sample_comparison.compare_explorations", read)
    response = client.post(
        f"/api/researches/{rid}/exploration/compare",
        json={
            "left": {"variables": ["m"], "matching_language_source": "wals"},
            "right": {"variables": ["n"]},
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["shared"][0]["identity"]["object_keys"] == ["l"]
    assert calls == [(rid, "wals", ["n"])]
