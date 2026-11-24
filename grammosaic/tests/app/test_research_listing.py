"""Persisted unsupported contents cannot disable the research chooser."""

from copy import deepcopy

from grammosaic.app.storage import ResearchRecord
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create


def test_list_is_summary_and_preserves_unsupported_record(clients):
    a, b, _ = clients
    old, current = create(a), create(a)
    db = a.app.state.database
    with db.session() as session:
        row = session.get(ResearchRecord, old["id"])
        payload = deepcopy(row.payload)
        payload.pop("materials")
        payload["bag"] = [{"id": "grambank:Y", "sha256": "original"}]
        row.payload = payload
        session.commit()
    response = a.get("/api/researches")
    assert response.status_code == 200, response.text
    entries = {r["id"]: r for r in response.json()}
    assert not entries[old["id"]]["available"]
    assert entries[old["id"]]["unavailable_reason"]
    assert entries[current["id"]]["available"]
    assert "bag" not in entries[current["id"]]
    assert a.get("/api/researches/" + old["id"]).status_code == 409
    assert a.get("/api/researches/" + current["id"]).status_code == 200
    assert b.get("/api/researches").json() == []
    assert b.get("/api/researches/" + old["id"]).status_code == 404
    with db.session() as session:
        assert session.get(ResearchRecord, old["id"]).payload == payload
    assert create(a)["id"]
