"""One persisted direction and scoped guidance shared by the workbench and assistant."""

from types import SimpleNamespace

from sqlalchemy import select

from grammosaic.app.reports import collect_materials
from grammosaic.app.storage import EventRow, ResearchRecord, TaskRow
from grammosaic.research.reading import current_requirements
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def test_initial_interest_starts_one_bounded_turn_and_survives_a_goal_change(clients, monkeypatch):
    client, _, _ = clients
    submitted = []
    runtime = client.app.state.assistant
    monkeypatch.setattr(runtime, "submit", lambda *args: submitted.append(args))
    initial = "亲属组织与领属表达之间有什么关联？"
    creation = op(question=initial, start_discussion=True)
    response = client.post("/api/researches", json=creation)
    assert response.status_code == 200, response.text
    study = response.json()
    root = f"/api/researches/{study['id']}"
    assert study["plans"] == [] and study["materials"] == []
    assert study["delegations"] == []
    assert not submitted[0][2].get("delegation_id")
    assert client.post("/api/researches", json=creation).json() == study
    assert len(client.get(root + "/tasks").json()) == 1

    command = op(expected_version=study["version"], text="先研究居住组织与领属表达")
    changed = client.post(root + "/goal", json=command)
    assert changed.status_code == 200, changed.text
    current = changed.json()
    assert client.post(root + "/goal", json=command).json() == current
    assert client.get(root).json()["question"] == command["text"]
    assert current["goal_origin"] == {"actor": "user", "task_id": None, "message_event_id": None}
    assert current["delegations"] == []
    assert (
        client.post(
            root + "/goal", json=op(expected_version=study["version"], text="过期编辑")
        ).status_code
        == 409
    )
    with runtime.store.database.session() as session:
        task = session.get(TaskRow, submitted[0][2]["id"])
        assert task.payload["question"] == initial
        assert task.payload["input"]["question"] == initial
        events = list(session.scalars(select(EventRow).where(EventRow.task_id == task.id)))
        messages = [event.payload["data"] for event in events if event.payload["kind"] == "message"]
        assert len(messages) == 1
        assert messages[0]["source"] == "initial_question" and messages[0]["role"] == "user"
        from grammosaic.app.research.user_messages import read_user_message

        original = read_user_message(session, task)
        assert original.text == initial
        assert original.operation_id == task.payload["request"]["operation_id"]


def test_scoped_guidance_is_corrected_withdrawn_and_read_from_persistence(clients):
    client, other, _ = clients
    study = create(client)
    root = f"/api/researches/{study['id']}"
    plan = client.post(root + "/plans", json=op(title="待定分析")).json()
    targets = [{"kind": "plan", "id": plan["id"]}]
    saved = client.post(
        root + "/requirements", json=op(text="这一分析中的居住类别需要区别解释", targets=targets)
    )
    assert saved.status_code == 200, saved.text
    first = saved.json()["requirements"][0]
    assert first["targets"] == targets and first["status"] == "active"
    assert first["history"] == []
    updated = client.post(
        root + "/requirements",
        json=op(
            requirement_id=first["id"],
            expected_version=1,
            text="本研究都应区分居住规则与实际居住",
            targets=[],
        ),
    ).json()["requirements"][0]
    assert updated["history"][0]["targets"] == targets
    assert updated["history"][0]["text"] == first["text"]
    assert updated["targets"] == []
    route = root + f"/requirements/{first['id']}/remove"
    assert other.post(route, json=op(expected_version=2)).status_code == 404
    withdrawn = client.post(route, json=op(expected_version=2)).json()["requirements"][0]
    assert withdrawn["status"] == "withdrawn" and withdrawn["version"] == 3
    assert current_requirements([withdrawn]) == []
    # Reopen a database session: this is not in-memory conversational state.
    with client.app.state.actions.database.session() as session:
        record = session.get(ResearchRecord, study["id"])
        assert record.payload["requirements"] == [withdrawn]
    assert client.get(root).json()["requirements"] == [withdrawn]


def test_guidance_cannot_silently_apply_another_studys_object(clients):
    client, _, _ = clients
    first, second = create(client), create(client)
    plan = client.post(f"/api/researches/{second['id']}/plans", json=op(title="另一研究")).json()
    root = f"/api/researches/{first['id']}"
    assert (
        client.post(
            root + "/requirements",
            json=op(text="指导", targets=[{"kind": "plan", "id": plan["id"]}]),
        ).status_code
        == 409
    )
    assert client.get(root).json()["requirements"] == []


def test_workbench_can_begin_ordinary_research_without_model_settings(clients, monkeypatch):
    client, _, _ = clients
    submitted = []
    monkeypatch.setattr(client.app.state.assistant, "submit", lambda *args: submitted.append(args))
    study = create(client)
    root = f"/api/researches/{study['id']}"
    command = op(request="查找居住组织资料，先解释可用测量")
    response = client.post(root + "/delegations", json=command)
    assert response.status_code == 200, response.text
    assert response.json()["plans"] == []
    delegation = response.json()["delegations"][0]
    assert delegation["request"] == command["request"] and delegation["plan"] is None
    assert delegation["origin"] == "user_action"
    assert not submitted[0][2]["background_delivery"]
    assert client.post(root + "/delegations", json=command).json() == response.json()
    assert len(submitted) == 1


def test_existing_report_read_accepts_planless_work_and_excludes_withdrawn_guidance(
    clients, monkeypatch
):
    client, _, _ = clients
    monkeypatch.setattr(client.app.state.assistant, "submit", lambda *args: None)
    study = create(client)
    root = f"/api/researches/{study['id']}"
    started = client.post(root + "/delegations", json=op(request="先找资料")).json()
    plan = client.post(root + "/plans", json=op(title="待定分析")).json()
    guidance = client.post(root + "/requirements", json=op(text="稍后撤回")).json()["requirements"][
        0
    ]
    client.post(root + f"/requirements/{guidance['id']}/remove", json=op(expected_version=1))
    service = client.app.state.actions.research
    owner = client.get("/api/auth/me").json()["id"]
    relationships = SimpleNamespace(plans=lambda *args, **kwargs: [])
    all_materials = collect_materials(service, relationships, owner, study["id"])
    assert all_materials.delegations[0].id == started["delegations"][0]["id"]
    assert all_materials.research.requirements == []
    selected = collect_materials(service, relationships, owner, study["id"], plan["id"])
    assert selected.delegations == []
    assert selected.plans[0].id == plan["id"]
