import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from grammosaic.app.http import create_app
from grammosaic.config import ResourceConfig
from grammosaic.storage.workspace import CodeRunRow
from tests.fixtures.workspace import (  # noqa: F401
    ORIGIN,
    create,
    edit_payload,
    op,
)
from tests.fixtures.workspace import clients as clients


def test_idempotency_and_concurrent_versions(clients):
    a, _, config = clients
    body = op(template="blank", title="One")
    first = a.post("/api/researches", json=body).json()
    assert a.post("/api/researches", json=body).json() == first
    assert a.post("/api/researches", json={**body, "title": "Other"}).status_code == 409
    app = create_app(config)
    other = TestClient(app, headers=ORIGIN)
    other.cookies.update(a.cookies)
    root = "/api/researches/" + first["id"]
    with ThreadPoolExecutor(2) as pool:
        results = list(
            pool.map(
                lambda item: item[0].patch(root, json=edit_payload(first, notes=item[1])),
                [(a, "left"), (other, "right")],
            )
        )
    assert sorted(x.status_code for x in results) == [200, 409]
    assert a.get(root).json()["version"] == 2
    other.close()
    app.state.database.dispose()


def test_description_writes_only_conflict_on_changed_fields(clients):
    client, _, _ = clients
    study = create(client)
    root = "/api/researches/" + study["id"]
    uploaded = client.post(
        root + "/files",
        params={"filename": "sample.csv", "purpose": "data", "operation_id": op()["operation_id"]},
        content=b"sample,value\na,1\n", headers={"Content-Type": "application/octet-stream"},
    )
    assert uploaded.status_code == 200, uploaded.text
    after_upload = client.get(root).json()
    goal = client.post(
        root + "/goal", json=op(expected_version=study["version"], text="New question")
    )
    assert goal.status_code == 200, goal.text
    notes = client.patch(root, json=edit_payload(after_upload, notes="Source checked"))
    assert notes.status_code == 200, notes.text
    assert notes.json()["question"] == "New question"
    assert notes.json()["notes"] == "Source checked"
    conflict = client.post(
        root + "/goal", json=op(expected_version=study["version"], text="Other question")
    )
    assert conflict.status_code == 409
    assert client.get(root).json()["question"] == "New question"


def test_research_web_preference_is_owned_and_survives_concurrent_description_saves(clients):
    client, other, config = clients
    owner = client.get("/api/auth/me").json()
    assert owner["web_search_available"] is config.web_available
    original = create(client)
    root = "/api/researches/" + original["id"]
    assert original["web_search_enabled"]
    off = {**edit_payload(original), "web_search_enabled": False}
    assert other.patch(root, json=off).status_code == 404
    assert client.patch(root, json=off).json()["web_search_enabled"] is False
    stale = {**edit_payload(original, notes="changed"), "web_search_enabled": True}
    saved = client.patch(root, json=stale).json()
    assert saved["notes"] == "changed" and not saved["web_search_enabled"]
    assert not client.get(root).json()["web_search_enabled"]
    assert client.patch(root, json=edit_payload(saved, title="Renamed")).status_code == 200
    enabled = client.patch(root, json={**edit_payload(saved), "web_search_enabled": True})
    assert enabled.status_code == 200
    assert client.get(root).json()["web_search_enabled"]
    disabled = client.post("/api/researches", json=op(web_search_enabled=False)).json()
    assert not disabled["web_search_enabled"]


def test_init_backup_preserves_accounts(tmp_path):
    from scripts.ops.initialize_workspace import initialize

    config = ResourceConfig(runtime_root=tmp_path)
    initialize(config)
    db = Path(tmp_path / "state/accounts.sqlite3")
    with sqlite3.connect(db) as connection:
        tables = connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    initialize(config)
    snapshots = list((tmp_path / "backups").glob("*.sqlite3"))
    assert len(snapshots) == 1
    with sqlite3.connect(snapshots[0]) as connection:
        assert (
            connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            == tables
        )


def test_expired_session_and_foreign_context_are_rejected(clients):
    a, b, config = clients
    r = create(a)
    assert (
        b.put(
            "/api/researches/" + r["id"] + "/view", json=op(expected_version=1, view=r["view"])
        ).status_code
        == 404
    )
    path = config.runtime_root / "state/accounts.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("UPDATE sessions SET expires_at='2000-01-01 00:00:00' WHERE user_id='user_a'")
    assert a.get("/api/auth/me").status_code == 401


def test_restore_never_overwrites_existing_state(tmp_path):
    from scripts.ops.restore_workspace import restore

    source, target = tmp_path / "source.sqlite", tmp_path / "restored.sqlite"
    with sqlite3.connect(source) as db:
        db.execute("CREATE TABLE saved(value TEXT)")
        db.execute("INSERT INTO saved VALUES('retained')")
    restore(source, target)
    with sqlite3.connect(target) as db:
        assert db.execute("SELECT value FROM saved").fetchone() == ("retained",)
    with pytest.raises(FileExistsError):
        restore(source, target)


def test_forwarded_browser_origin_is_explicit_and_exact(tmp_path):
    config = ResourceConfig(
        runtime_root=tmp_path, extra_browser_origins=("http://localhost:57531",)
    )
    app = create_app(config)
    client = TestClient(app)
    try:
        # Invalid credentials reach schema validation only for an allowed origin;
        # this does not create an account/session or require initialized storage.
        assert (
            client.post(
                "/api/auth/login", json={}, headers={"Origin": "http://localhost:57531"}
            ).status_code
            == 422
        )
        for origin in (
            "http://localhost:57532",
            "http://localhost:5173",
            "http://127.0.0.1:8000",
            "https://localhost:57531",
            "http://localhost:57531.evil.example",
            "null",
            "https://evil.example",
        ):
            assert (
                client.post(
                    "/api/auth/login",
                    json={},
                    headers={"Origin": origin, "X-Forwarded-Host": "localhost:57531"},
                ).status_code
                == 403
            )
        assert client.post("/api/auth/login", json={}).status_code == 403
    finally:
        client.close()
        app.state.database.dispose()
    locked = create_app(config, allowed_origins=[])
    other = TestClient(locked)
    try:
        assert other.post("/api/auth/login", json={}, headers=ORIGIN).status_code == 403
    finally:
        other.close()
        locked.state.database.dispose()


@pytest.mark.parametrize("host", ["localhost:49209", "127.0.0.1:49210", "[::1]:49211"])
def test_local_forward_accepts_only_its_own_origin(tmp_path, host):
    app = create_app(ResourceConfig(runtime_root=tmp_path))
    client = TestClient(app, headers={"Host": host})
    try:
        assert (
            client.post(
                "/api/auth/login", json={}, headers={"Origin": f"http://{host}"}
            ).status_code
            == 422
        )
        for origin in ("http://localhost:49212", "https://evil.example", "null"):
            assert (
                client.post("/api/auth/login", json={}, headers={"Origin": origin}).status_code
                == 403
            )
    finally:
        client.close()
        app.state.database.dispose()


def test_layout_context_only_changes_view_version(clients):
    a, _, _ = clients
    r = create(a)
    assert r["view"]["inspector"] == "assistant"
    view = {
        **r["view"],
        "center": "source",
        "reader_return": "analysis",
        "reader": {"document_id": "source-document", "release": "current", "page": 3},
        "analysis_scroll": 480,
        "inspector_collapsed": True,
    }
    response = a.put(
        f"/api/researches/{r['id']}/view", json=op(expected_version=r["view_version"], view=view)
    )
    assert response.status_code == 200
    current = a.get(f"/api/researches/{r['id']}").json()
    assert current["version"] == r["version"]
    assert current["analyses"] == r["analyses"]
    assert current["view"]["analysis_scroll"] == 480
    assert current["view"]["inspector_collapsed"] is True
    assert current["view"]["center"] == "source"
    assert current["view"]["reader_return"] == "analysis"
    assert current["view"]["reader"]["document_id"] == "source-document"
    assert current["view"]["reader"]["page"] == 3
    assert current["view_version"] == r["view_version"] + 1


def test_selection_inputs_survive_reload_without_changing_an_explicit_edition(clients):
    client, _, _ = clients
    research = create(client)
    root = f"/api/researches/{research['id']}"
    inputs = [
        {
            "id": identity, "name": identity,
            "measurement": {"id": identity, "sha256": "saved"},
            "scope": {"kind": "language"},
            "adoption": {"id": identity, "digest": digest * 64},
        }
        for identity, digest in (("shown", "a"), ("sample-only", "b"))
    ]
    reference = {
        "kind": "exploration",
        "query": {
            "variables": ["shown"],
            "sample_variables": ["shown", "sample-only"],
            "input_materials": inputs,
        },
        "reading": {"view": "table"},
        "object_keys": ["language:a"],
        "common_sample_ref": "original-sample",
    }
    view = {
        **research["view"],
        "center": "exploration",
        "active_exploration_id": "current",
        "explorations": [
            {"id": "current", "title": "A", "reference": reference, "selection_snapshot": True},
            {"id": "fixed", "title": "B", "reference": reference},
        ],
    }
    response = client.put(
        root + "/view", json=op(expected_version=research["view_version"], view=view)
    )
    assert response.status_code == 200, response.text
    current, fixed = client.get(root).json()["view"]["explorations"]
    assert current["selection_snapshot"] is True
    assert not fixed.get("selection_snapshot")
    assert current["reference"] == fixed["reference"]
    saved = current["reference"]["query"]["input_materials"]
    assert [item["adoption"] for item in saved] == [item["adoption"] for item in inputs]


def test_exploration_pages_keep_distinct_materials_and_active_page_in_reader(clients):
    a, _, _ = clients
    research = create(a)
    root = f"/api/researches/{research['id']}"
    assert research["view"]["center"] == "overview"
    assert research["view"]["explorations"] == []
    assert research["view"]["active_exploration_id"] is None

    explorations = [
        {
            "id": page_id,
            "title": title,
            "reference": {
                "kind": "exploration",
                "query": {"variables": [material_id]},
                "reading": {"view": "map", "variable_id": "measurement"},
            },
        }
        for page_id, title, material_id in (
            ("first", "First scope", "material-a"),
            ("second", "Second scope", "material-b"),
        )
    ]
    view = {
        **research["view"],
        "center": "exploration",
        "explorations": explorations,
        "active_exploration_id": "second",
    }
    response = a.put(root + "/view", json=op(expected_version=research["view_version"], view=view))
    assert response.status_code == 200
    current = a.get(root).json()
    reader_view = {
        **current["view"],
        "center": "source",
        "reader_return": "exploration",
        "reader": {"document_id": "source-document", "release": "current"},
    }
    response = a.put(
        root + "/view", json=op(expected_version=current["view_version"], view=reader_view)
    )
    assert response.status_code == 200
    saved_view = a.get(root).json()["view"]
    assert saved_view["center"] == "source"
    assert saved_view["reader_return"] == "exploration"
    assert saved_view["active_exploration_id"] == "second"
    assert [
        (
            page["id"],
            page["title"],
            page["reference"]["query"]["variables"],
            page["reference"]["reading"]["variable_id"],
        )
        for page in saved_view["explorations"]
    ] == [
        ("first", "First scope", ["material-a"], "measurement"),
        ("second", "Second scope", ["material-b"], "measurement"),
    ]


def test_view_uses_explicit_center_without_historical_switches():
    from pydantic import ValidationError

    from grammosaic.research.workbench.views import ViewState

    view = ViewState(reader={"document_id": "document", "release": "current"})
    assert view.center == "overview"
    assert ViewState(center="source", reader=view.reader).center == "source"
    reader_returns = (
        "overview",
        "exploration",
        "processing",
        "analysis",
        "candidates",
    )
    for center in (*reader_returns, "source"):
        assert ViewState(center=center).center == center
    for center in reader_returns:
        assert ViewState(center="source", reader_return=center).reader_return == center
    for center in ("sample", "report"):
        for field in ("center", "reader_return"):
            with pytest.raises(ValidationError):
                ViewState.model_validate({field: center})
    for field in (
        "candidates_open",
        "report_open",
        "initial_candidates_seen",
        "initial_candidates_deferred",
        "candidate_dialog",
        "candidate_origin",
        "question_collapsed",
        "selection_origin",
        "canvas_scroll",
    ):
        with pytest.raises(ValidationError):
            ViewState.model_validate({field: True})


def test_owner_isolation_and_current_research_delete(clients):
    a, b, _ = clients
    study = create(a)
    root = f"/api/researches/{study['id']}"
    assert study["bag"] == []
    assert b.get(root).status_code == 404
    assert b.patch(root, json=edit_payload(study)).status_code == 404
    assert b.get(root + "/history").status_code == 404
    other = create(b)
    database = a.app.state.database
    with database.session() as session:
        session.add_all(
            [
                CodeRunRow(
                    id=key, research_id=research, operation_id=key, payload={"status": status}
                )
                for key, research, status in (
                    ("target-run", study["id"], "running"),
                    ("other-run", other["id"], "succeeded"),
                )
            ]
        )
        session.commit()
    assert a.request("DELETE", root, json=op(expected_version=study["version"])).status_code == 409
    with database.session() as session:
        session.get(CodeRunRow, "target-run").payload = {"status": "succeeded"}
        session.commit()
    response = a.request("DELETE", root, json=op(expected_version=study["version"]))
    assert response.status_code == 200, response.text
    assert a.get(root).status_code == 404
    with database.session() as session:
        assert session.get(CodeRunRow, "target-run") is None
        assert session.get(CodeRunRow, "other-run").research_id == other["id"]


def test_bag_exploration_and_analyses_are_independent(clients, monkeypatch):
    a, b, _ = clients
    research = create(a)
    root = f"/api/researches/{research['id']}"
    from tests.fixtures.measurements import definition, install_definitions

    service = a.app.state.research
    install_definitions(
        service,
        monkeypatch,
        {identity: definition(identity) for identity in ("grambank:Y", "grambank:Z")},
    )
    variables = [{"id": i, "sha256": "original"} for i in ("grambank:Y", "grambank:Z")]
    added = a.post(root + "/bag", json={"variables": variables})
    assert added.status_code == 200, added.text
    materials = added.json()["materials"]
    query = {"variables": added.json()["bag"]}
    explored = a.put(root + "/exploration", json={"query": query})
    assert explored.status_code == 200, explored.text
    first = a.post(root + "/analyses", json=op(title="First")).json()
    second = a.post(root + "/analyses", json=op(title="Second")).json()
    assert first["id"] != second["id"] and first["code_run_ids"] == []
    assert b.get(root + "/analyses/" + first["id"]).status_code == 404
    removed = a.delete(root + "/bag/" + materials[1]["id"]).json()
    assert removed["bag"] == [materials[0]["id"]]
    assert removed["analyses"] == [first, second]
    assert removed["exploration"] == explored.json()["exploration"]
    assert removed["exclusions"] == []
    # A shelf action is not a scientific exclusion, so explicit reuse remains direct.
    restored = a.post(root + "/bag", json={"material_ids": [materials[1]["id"]]})
    assert restored.status_code == 200, restored.text
    edited = a.patch(
        root + "/analyses/" + first["id"],
        json=op(title="Edited first"),
    )
    assert edited.status_code == 200, edited.text
    current = a.get(root).json()
    assert second in current["analyses"]
    assert current["bag"] == added.json()["bag"]
    assert current["exploration"] == removed["exploration"]
    assert edited.json()["title"] == "Edited first" and edited.json() in current["analyses"]


def test_analysis_edit_retries_return_immutable_receipt_and_conflicting_request_is_rejected(
    clients,
):
    a, _, _ = clients
    root = f"/api/researches/{create(a)['id']}/analyses"
    first = a.post(root, json=op(title="First")).json()
    second = a.post(root, json=op(title="Second")).json()
    request = op(title="Changed")
    target = root + "/" + first["id"]
    edited = a.patch(target, json=request)
    assert edited.status_code == 200 and edited.json()["title"] == "Changed"
    fresh = a.patch(target, json=op(title="Later"))
    assert fresh.status_code == 200
    assert a.patch(target, json=request).json() == edited.json()
    assert a.get(target).json() == fresh.json()
    assert a.patch(target, json={**request, "title": "Other"}).status_code == 409
    assert a.patch(root + "/" + second["id"], json=request).status_code == 409
    assert a.get(root + "/" + second["id"]).json() == second


@pytest.mark.parametrize("route", ["read", "map"])
def test_exploration_read_checks_owner_before_accessing_sources(clients, monkeypatch, route):
    a, b, _ = clients
    root = f"/api/researches/{create(a)['id']}"
    service = a.app.state.research
    calls = []
    monkeypatch.setattr(service, "exploration_assets", lambda: calls.append("read"))
    response = b.post(root + f"/exploration/{route}", json={"variables": ["grambank:Y"]})
    assert response.status_code == 404 and not calls


def test_retrieval_progress_uses_live_service_state_without_loading_models(clients, monkeypatch):
    a, _, _ = clients
    status = {
        "state": "loading",
        "stage": "正在加载嵌入模型权重",
        "elapsed_seconds": 12.5,
        "error": None,
        "keyword_state": "ready",
        "semantic_state": "not_checked",
    }
    monkeypatch.setattr(a.app.state.assistant.retrieval, "status", lambda: status)
    response = a.get("/api/retrieval/status")
    assert response.status_code == 200
    assert response.json() == status
    status.update(state="failed", stage="初始化失败", error="GPU 未配置")
    assert a.get("/api/retrieval/status").json()["state"] == "failed"


def test_candidate_reader_restores_exact_batch_measurement_and_reading(clients):
    client, _, _ = clients
    research = create(client)
    root = f"/api/researches/{research['id']}"
    candidates = dict(
        task_id="saved-batch",
        selected=["selected"],
        query="residence",
        scroll=170,
        group_id="kinship",
        page=2,
        active=dict(id="EA1", sha256="original-definition"),
        reading_scroll=420,
        detail=True,
    )
    response = client.put(
        root + "/view",
        json=op(
            expected_version=research["view_version"],
            view={**research["view"], "center": "candidates", "candidates": candidates},
        ),
    )
    assert response.status_code == 200, response.text
    saved = client.get(root).json()
    assert saved["view"]["candidates"] == candidates
    assert saved["version"] == research["version"]


def test_only_fingerprinted_frontend_assets_can_be_cached(tmp_path):
    from fastapi.staticfiles import StaticFiles

    app = create_app(ResourceConfig(runtime_root=tmp_path / "runtime"))
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "index-abcdefgh.js").write_text("export const ready = true;")
    (assets / "plain.js").write_text("export const mutable = true;")
    app.mount("/assets", StaticFiles(directory=assets))
    client = TestClient(app)
    try:
        saved = client.get("/assets/index-abcdefgh.js")
        assert saved.status_code == 200
        assert saved.headers["cache-control"] == "public, max-age=31536000, immutable"
        for path in ("/assets/plain.js", "/assets/missing-abcdefgh.js", "/openapi.json"):
            assert client.get(path).headers["cache-control"] == "no-store"
    finally:
        client.close()
        app.state.database.dispose()


def test_runtime_restore_uses_one_snapshot_and_only_research_assets(tmp_path):
    from scripts.ops.initialize_workspace import initialize
    from scripts.ops.restore_workspace import restore_runtime

    source, target = tmp_path / "snapshot", tmp_path / "study"
    initialize(ResourceConfig(runtime_root=source, database_url_override=None))
    with sqlite3.connect(source / "state/accounts.sqlite3") as db:
        db.execute("CREATE TABLE scripts(version TEXT)")
        db.execute("INSERT INTO scripts VALUES('frozen revision')")
    for name in ("uploads", "code-runs", "releases"):
        (source / name).mkdir()
        (source / name / "sample").write_bytes(name.encode())
    restore_runtime(source, target, current=source)
    with sqlite3.connect(target / "state/accounts.sqlite3") as db:
        assert db.execute("SELECT version FROM scripts").fetchone() == ("frozen revision",)
    for name in ("uploads", "code-runs"):
        assert not (target / name / "sample").exists()  # no registered owner
    assert not (target / "releases").exists()
    with pytest.raises(ValueError):
        restore_runtime(source, target, current=source)
    with pytest.raises(ValueError):
        restore_runtime(source, source / "nested", current=source)
