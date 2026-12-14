"""Registration invitation checks precede any account or session writes."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from grammosaic.app.accounts.initialization import initialize_accounts
from grammosaic.app.accounts.records import SessionRecord, UserRecord
from grammosaic.app.http import create_app
from grammosaic.config import ResourceConfig

INVITATION = "synthetic-registration-invitation"
CREDENTIALS = {"username": "invited-reader", "password": "isolated-test-password"}


@pytest.fixture
def registration_app(tmp_path):
    apps = []

    def make(invitation=INVITATION):
        config = ResourceConfig(
            _env_file=None,
            environment="test",
            runtime_root=tmp_path / str(len(apps)),
            database_url_override=None,
            registration_invite_code=invitation,
        )
        app = create_app(config)
        initialize_accounts(app.state.database)
        client = TestClient(app, headers={"Origin": "http://127.0.0.1:9019"})
        apps.append((app, client))
        return app, client, config

    yield make
    for app, client in apps:
        client.close()
        app.state.assistant.close()
        app.state.assistant.store.service.numerical_executor.shutdown(
            wait=True, cancel_futures=True
        )
        app.state.preparations.close()
        app.state.preparations.assets.close()
        app.state.database.dispose()


def account_counts(app):
    with app.state.database.session() as session:
        return tuple(
            session.scalar(select(func.count()).select_from(record))
            for record in (UserRecord, SessionRecord)
        )


@pytest.mark.parametrize(
    ("invitation", "status"),
    [(None, 422), ("incorrect-invitation", 403), ("", 422)],
)
def test_missing_or_wrong_invitation_does_not_create_accounts(registration_app, invitation, status):
    app, client, _ = registration_app()
    body = dict(CREDENTIALS)
    if invitation is not None:
        body["invite_code"] = invitation
    response = client.post("/api/auth/register", json=body)
    assert response.status_code == status
    if status == 403:
        assert response.json()["detail"] == "邀请码不正确"
    assert INVITATION not in response.text
    assert "grammosaic_session" not in response.cookies
    assert account_counts(app) == (0, 0)


def test_valid_invitation_creates_ordinary_account_and_login_needs_no_invitation(registration_app):
    app, client, config = registration_app()
    response = client.post("/api/auth/register", json={**CREDENTIALS, "invite_code": INVITATION})
    assert response.status_code == 200, response.text
    assert response.json() == {
        "id": CREDENTIALS["username"], "username": CREDENTIALS["username"],
        "web_search_available": config.web_available,
    }
    assert INVITATION not in response.text
    assert response.cookies["grammosaic_session"]
    assert account_counts(app) == (1, 1)
    assert client.get("/api/auth/me").json() == response.json()
    assert client.post("/api/auth/logout").status_code == 204
    login = client.post("/api/auth/login", json=CREDENTIALS)
    assert login.status_code == 200, login.text
    assert login.json() == response.json()
    assert login.cookies["grammosaic_session"]
    assert client.get("/api/auth/me").json() == response.json()


def test_unconfigured_registration_fails_closed(registration_app):
    app, client, _ = registration_app(None)
    response = client.post("/api/auth/register", json={**CREDENTIALS, "invite_code": INVITATION})
    assert response.status_code == 503
    assert response.json()["detail"] == "暂未开放注册"
    assert INVITATION not in response.text
    assert "grammosaic_session" not in response.cookies
    assert account_counts(app) == (0, 0)


def test_invitation_is_required_without_secret_in_schema_or_config_repr(registration_app):
    _, client, config = registration_app()
    response = client.get("/openapi.json")
    assert response.status_code == 200
    assert INVITATION not in response.text
    assert INVITATION not in repr(config)
    assert INVITATION not in config.model_dump_json()
    schema = response.json()
    body = schema["paths"]["/api/auth/register"]["post"]["requestBody"]["content"][
        "application/json"
    ]["schema"]
    registration = schema["components"]["schemas"][body["$ref"].rsplit("/", 1)[-1]]
    assert "invite_code" in registration["required"]
    assert "default" not in registration["properties"]["invite_code"]


def test_invitation_config_defaults_closed_and_reads_private_environment(monkeypatch, tmp_path):
    monkeypatch.delenv("GRAMMOSAIC_REGISTRATION_INVITE_CODE", raising=False)
    config = ResourceConfig(_env_file=None, runtime_root=tmp_path, database_url_override=None)
    assert config.registration_invite_code is None
    monkeypatch.setenv("GRAMMOSAIC_REGISTRATION_INVITE_CODE", INVITATION)
    configured = ResourceConfig(_env_file=None, runtime_root=tmp_path, database_url_override=None)
    assert configured.registration_invite_code.get_secret_value() == INVITATION
    assert INVITATION not in repr(configured)
    assert INVITATION not in configured.model_dump_json()
