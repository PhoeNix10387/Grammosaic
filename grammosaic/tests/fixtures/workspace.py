"""Reusable isolated workspace fixtures; no test module imports."""

from concurrent.futures import Future
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from grammosaic.app.accounts.initialization import initialize_accounts
from grammosaic.app.http import create_app
from grammosaic.app.storage import TABLES
from grammosaic.config import ResourceConfig
from grammosaic.platform.database import Base, Database

ORIGIN = {"Origin": "http://127.0.0.1:9019"}


class ManualExecutor:
    def __init__(self):
        self.jobs = []

    def submit(self, fn, *args):
        future = Future()
        self.jobs.append((future, fn, args))
        return future

    def submit_run(self, run, fn, *args):
        if run.background:
            return self.submit(fn, *args)
        future = Future()
        future.set_result(fn(*args))
        return future

    def cancel_pending(self, identity):
        # Exercise the worker-side stop check as if the job had already left the queue.
        pass

    def run(self):
        future, fn, args = self.jobs.pop(0)
        try:
            result = fn(*args)
        except Exception as error:
            future.set_exception(error)
            raise
        future.set_result(result)
        return result

    def drain(self):
        while self.jobs:
            self.run()


def op(**kwargs):
    return {"operation_id": str(uuid4()), **kwargs}


@pytest.fixture
def clients(tmp_path):
    yield from study_clients(tmp_path)


def study_clients(tmp_path, **options):
    config = ResourceConfig(
        runtime_root=tmp_path,
        **options,
        database_url_override=None,
        registration_invite_code="isolated-test-invitation",
    )
    db = Database(config.database_url)
    initialize_accounts(db)
    Base.metadata.create_all(db.engine, tables=TABLES)
    app = create_app(config)
    a, b = TestClient(app, headers=ORIGIN), TestClient(app, headers=ORIGIN)
    for client, username in ((a, "user_a"), (b, "user_b")):
        assert (
            client.post(
                "/api/auth/register",
                json={
                    "username": username,
                    "password": "password123",
                    "invite_code": "isolated-test-invitation",
                },
            ).status_code
            == 200
        )
    yield a, b, config
    a.close()
    b.close()
    db.dispose()
    app.state.database.dispose()


def create(client, template="blank"):
    return client.post("/api/researches", json=op(template=template, title="Study")).json()


def edit_payload(r, **patch):
    return op(
        expected_version=r["version"],
        **{k: patch.get(k, r[k]) for k in ("title", "question", "notes")},
    )


def trial_item(measurement, *, name=None, scope=None, identity=None):
    """A distinct draft identity over an exact synthetic measurement reference."""
    side = "language" if measurement["id"].partition(":")[0] in {"grambank", "wals"} else "society"
    return {
        "id": identity or "draft:" + measurement["id"],
        "measurement": measurement,
        "name": name or measurement["id"],
        "scope": scope or {"kind": side},
    }


def seed_trial(client, root, *, variables, focus=None, transform_draft=None):
    """Create stored draft data to exercise the current read and recovery paths."""
    from grammosaic.app.storage import ResearchRecord
    from grammosaic.research.objects import ResearchTrial

    with client.app.state.database.session() as session:
        record = session.get(ResearchRecord, root.rsplit("/", 1)[-1])
        current = record.payload.get("trial")
        trial = ResearchTrial(
            id=current["id"] if current else str(uuid4()),
            version=current["version"] + 1 if current else 1,
            variables=variables,
            focus=focus or {},
            transform_draft=transform_draft,
        ).model_dump(mode="json")
        record.payload = {**record.payload, "trial": trial}
        session.commit()
    return trial


def publish_trial(client, root, trial, item_ids=None):
    response = client.post(
        root + "/trial/save-materials",
        json=op(
            expected_trial_version=trial["version"],
            item_ids=item_ids or [item["id"] for item in trial["variables"]],
        ),
    )
    assert response.status_code == 200, response.text
    return response.json()


def plan_content(plan, **patch):
    return {
        **{
            key: plan[key]
            for key in ("title", "question", "variables", "definition", "objective", "outputs")
        },
        **patch,
    }
