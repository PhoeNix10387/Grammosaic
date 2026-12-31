"""Reusable isolated workspace fixtures; no test module imports."""

from concurrent.futures import Future
from contextlib import ExitStack
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from grammosaic.app.accounts.initialization import initialize_accounts
from grammosaic.app.http import create_app
from grammosaic.config import ResourceConfig
from grammosaic.platform.database import Base, Database
from grammosaic.storage.workspace import TABLES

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

    def shutdown(self, wait=True, *, cancel_futures=False):
        if cancel_futures:
            pending, self.jobs = self.jobs, []
            for future, *_ in pending:
                future.cancel()
        elif wait:
            self.drain()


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
    # These two clients share an app without entering its recovery lifespan.
    # Join the workers before pytest can reuse this study's temporary path.
    with ExitStack() as cleanup:
        db = Database(config.database_url)
        cleanup.callback(db.dispose)
        initialize_accounts(db)
        Base.metadata.create_all(db.engine, tables=TABLES)
        app = create_app(config)
        cleanup.callback(app.state.database.dispose)
        cleanup.callback(app.state.assets.close)
        cleanup.callback(app.state.research.numerical_executor.shutdown)
        cleanup.callback(app.state.research.upload_preparation.close)
        cleanup.callback(app.state.assistant.close)
        a, b = TestClient(app, headers=ORIGIN), TestClient(app, headers=ORIGIN)
        cleanup.callback(a.close)
        cleanup.callback(b.close)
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


def create(client, template="blank"):
    return client.post("/api/researches", json=op(template=template, title="Study")).json()


def edit_payload(r, **patch):
    return op(
        expected_version=r["version"],
        **{k: patch.get(k, r[k]) for k in ("title", "question", "notes")},
    )


def plan_content(plan, **patch):
    return {
        **{
            key: plan[key]
            for key in ("title", "question", "variables", "definition", "objective", "outputs")
        },
        **patch,
    }
