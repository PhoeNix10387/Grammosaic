"""Current preparation boundary: domain values, ownership and actual source identity."""

from tests.fixtures.assistant.frozen_reviews import frozen as frozen
from tests.fixtures.workspace import clients as clients


def test_options_and_sources_share_current_binding(frozen):
    f = frozen
    response = f.a.post(f.base + "/options", json={**f.ref, "variable_ids": ["dplace:X"]})
    assert response.status_code == 200, response.text
    value = response.json()
    assert value["value"]["binding"]["source_preparation_id"] == f.source.id
    location = value["measurements"][0]["source"]
    read = f.a.post(f.base + "/source-location", json={**f.ref, "location": location})
    assert read.status_code == 200, read.text
    assert (
        f.b.post(f.base + "/options", json={**f.ref, "variable_ids": ["dplace:X"]}).status_code
        == 404
    )
    assert (
        f.a.post(f.base + "/binding", json={**f.ref, "expected_generation": 99}).status_code == 409
    )
    assert (
        f.a.post(f.base + "/binding", json={**f.ref, "source_preparation_id": "other"}).status_code
        == 409
    )
