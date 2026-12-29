"""One browser's scientific editing is outside every browser's navigation writes."""

from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import inspect, select

from grammosaic.platform.database import Base, Database
from grammosaic.research.workbench.state import EditResearch
from grammosaic.storage.workspace import (
    TABLES,
    ActivitySourceRow,
    PrivacyDomain,
    ProcessingDraftRow,
    ReceiptRecord,
    WorkbenchRevisionRow,
)
from scripts.ops.initialize_workspace import initialize_schema
from tests.fixtures.assistant.report_author import writing_task
from tests.fixtures.data.code_foundation import code_foundation as code_foundation
from tests.fixtures.parallel_materials import adopt, ok
from tests.fixtures.research_journey import journey as journey
from tests.fixtures.workspace import edit_payload, op


def binary(material, selected="Y1-1"):
    return {
        "id": "binary",
        "mode": "transform",
        "title": "是否具有特征",
        "material_ids": [material["id"]],
        "draft": {
            "input_materials": [material],
            "transform": {
                "name": "有" if selected == "Y1-1" else "无",
                "method": {"kind": "binary", "selected_codes": [selected]},
            },
        },
    }


def test_release_initialization_adds_the_processing_table_to_an_existing_workspace(tmp_path):
    from grammosaic.app.accounts.initialization import initialize_accounts

    url = f"sqlite+pysqlite:///{tmp_path / 'workspace.sqlite3'}"
    database = Database(url)
    try:
        initialize_accounts(database)
        entry = ProcessingDraftRow.__table__
        Base.metadata.create_all(database.engine, tables=[t for t in TABLES if t is not entry])
        assert not inspect(database.engine).has_table(entry.name)
        with database.session() as session:
            original = session.scalar(select(PrivacyDomain.id))
        initialize_schema(url, runtime_root=tmp_path)
        initialize_schema(url, runtime_root=tmp_path)
        assert inspect(database.engine).has_table(entry.name)
        with database.session() as session:
            assert session.scalar(select(PrivacyDomain.id)) == original
    finally:
        database.dispose()


def test_switch_page_bookmark_and_view_retry_cannot_restore_old_coding(journey):
    f = journey
    material = adopt(f, "grambank:Y1")
    url = f.root + "/processing-drafts"
    first_command = op(page=binary(material))
    first = ok(f.a.put(url, json=first_command))
    assert first["page"]["revision"] == 1
    second_window = ok(f.a.get(f.root))
    current = ok(f.a.put(url, json=op(page={**binary(material, "Y1-0"), "revision": 1})))
    additional = ok(f.a.put(url, json=op(page={**binary(material), "id": "another"})))
    assert current["page"]["revision"] == 2
    bookmark = op(expected_view_version=second_window["view_version"], continuity={})
    saved = ok(f.a.put(f.root + "/continuity", json=bookmark))
    view = {**second_window["view"], "center": "overview"}
    view.pop("continuity")
    stale = op(expected_version=second_window["view_version"], view=view)
    response = f.a.put(f.root + "/view", json=stale)
    assert response.status_code == 409 and response.json()["code"] == "view_position_changed"
    clear = {**view, "continuity": None}
    for endpoint, request in (
        ("/continuity", op(expected_view_version=second_window["view_version"], continuity={})),
        ("/view", op(expected_version=stale["expected_version"], view=clear)),
        ("/view", op(expected_version=saved["view_version"], view=clear)),
        ("/view", op(expected_version=saved["view_version"] + 1, view=view)),
        ("/view", {**stale, "operation_id": bookmark["operation_id"]}),
    ):
        response = f.a.put(f.root + endpoint, json=request)
        assert response.status_code == 409 and response.json()["code"] == "conflict"
    retry = op(expected_version=saved["view_version"], view=view)
    accepted = ok(f.a.put(f.root + "/view", json=retry))
    assert "processing_drafts" not in accepted and accepted["view"]["continuity"] == saved["value"]
    assert ok(f.a.put(f.root + "/continuity", json=bookmark)) == saved
    assert ok(f.a.put(url, json=first_command)) == first
    reopened = ok(f.a.get(f.root))
    drafts = {page["id"]: page for page in reopened["processing_drafts"]}
    assert drafts == {"binary": current["page"], "another": additional["page"]}
    assert drafts["binary"]["draft"]["transform"]["name"] == "无"
    assert drafts["binary"]["draft"]["transform"]["method"]["selected_codes"] == ["Y1-0"]
    assert reopened["materials"] == second_window["materials"]
    assert reopened["version"] == second_window["version"]
    # Even an incorrectly assembled view cannot smuggle an editor back into storage.
    view["processing_pages"] = [first["page"]]
    assert f.a.put(
        f.root + "/view", json=op(expected_version=reopened["view_version"], view=view)
    ).status_code == 422


def test_each_edit_has_its_own_revision_and_unchanged_operations_can_be_retried(journey):
    f = journey
    material = adopt(f, "grambank:Y1")
    url = f.root + "/processing-drafts"
    one = ok(f.a.put(url, json=op(page=binary(material))))["page"]
    two = ok(f.a.put(url, json=op(page={**binary(material), "id": "scope", "mode": "scope"})))
    drafts = [
        op(page={**one, "draft": {**one["draft"], "editor": "first unsent label"}}),
        op(page={
            **two["page"],
            "draft": {"scopes": {"language": {"excluded_family_roots": ["family"]}}},
        }),
    ]
    with ThreadPoolExecutor(max_workers=2) as pool:
        both = list(pool.map(lambda body: ok(f.a.put(url, json=body))["page"], drafts))
        assert [item["revision"] for item in both] == [2, 2]
        assert ok(f.a.put(url, json=op(page=drafts[0]["page"])))["page"] == both[0]
        same_edit = dict(drafts[0]["page"], mode="scope", source_exploration_id="other-window")
        resumed = ok(f.a.put(url, json=op(page=same_edit)))["page"]
        assert resumed["revision"] == 2
        assert resumed["draft"] == both[0]["draft"]
        competing = [op(page={**both[0], "title": name}) for name in ("A", "B")]
        results = list(pool.map(lambda body: f.a.put(url, json=body), competing))
    assert sorted(r.status_code for r in results) == [200, 409]
    rejected = next(r.json() for r in results if r.status_code == 409)
    assert rejected["code"] == "processing_draft_conflict"
    winner = next(r.json()["page"] for r in results if r.status_code == 200)
    assert winner["revision"] == 3
    assert ok(f.a.put(url, json=drafts[0]))["page"] == both[0]
    reopened = {p["id"]: p for p in ok(f.a.get(f.root))["processing_drafts"]}
    assert reopened == {"binary": winner, "scope": both[1]}
    invalid = f.a.put(url, json={**drafts[0], "page": winner})
    assert invalid.status_code == 409 and invalid.json()["code"] == "conflict"


def test_discard_and_deletion_cannot_be_undone_by_late_edits(journey):
    f = journey
    material = adopt(f, "grambank:Y1")
    study = f.research["id"]
    url = f.root + "/processing-drafts"
    original = op(page=binary(material))
    assert f.b.put(url, json=original).status_code == 404
    page = ok(f.a.put(url, json=original))["page"]
    assert f.b.put(url, json=original).status_code == 404
    changed = ok(f.a.put(url, json=op(page={**page, "title": "changed"})))["page"]
    assert f.a.put(url, json=op(page=page, discard=True)).status_code == 409
    discard = op(page=changed, discard=True)
    removed = ok(f.a.put(url, json=discard))
    assert removed["discarded"] and removed["page"]["revision"] == 3
    assert ok(f.a.put(url, json=discard)) == removed
    assert ok(f.a.put(url, json=original))["page"] == page
    for version in (0, 1, 2, 3):
        late = f.a.put(url, json=op(page={**changed, "revision": version}))
        assert late.status_code == 409 and late.json()["code"] == "processing_draft_conflict"
    unsaved = {**binary(material), "id": "never-saved"}
    ok(f.a.put(url, json=op(page=unsaved, discard=True)))
    assert f.a.put(url, json=op(page=unsaved)).status_code == 409
    assert ok(f.a.get(f.root))["processing_drafts"] == []
    with f.service.database.session() as session:
        assert session.get(ProcessingDraftRow, (study, "binary")).payload is None
        receipt = session.get(ReceiptRecord, (f.owner, original["operation_id"]))
        assert receipt.result == {"research_id": study, "revision": 1}
    ok(f.a.put(url, json=op(page={**binary(material), "id": "retained"})))
    version = ok(f.a.get(f.root))["version"]
    ok(f.a.request("DELETE", f.root, json=op(expected_version=version)))
    with f.service.database.session() as session:
        assert session.scalar(select(ProcessingDraftRow).filter_by(research_id=study)) is None
        assert session.get(ReceiptRecord, (f.owner, original["operation_id"])) is None
        results = session.scalars(select(ReceiptRecord.result).filter_by(owner_id=f.owner))
        assert [row for row in results if row.get("research_id", row.get("id")) == study] == [
            {"id": study, "deleted": True}
        ]
    assert f.a.put(url, json=original).status_code == 404


def test_editor_contents_never_enter_published_history_or_assistant_input(journey):
    f = journey
    material = adopt(f, "grambank:Y1")
    study = f.research["id"]

    def published():
        with f.service.database.session() as session:
            feed = session.get(WorkbenchRevisionRow, study)
            sources = session.scalars(select(ActivitySourceRow.id).filter_by(research_id=study))
            return (
                f.service.get(f.owner, study),
                f.service.assistant_state(f.owner, study, normalized=True),
                ok(f.a.get(f.root + "/revisions")),
                feed.revision if feed else None,
                set(sources),
            )

    before = published()
    assert "processing_drafts" not in before[1]
    assert all("processing_drafts" not in step["research"] for step in before[2])
    initial = ok(f.a.get(f.root))
    assert initial["processing_drafts"] == []
    activity = f.root + "/tasks?view=workbench"
    etag = f.a.get(activity).headers["etag"]
    page = binary(material)
    page["draft"]["editor"] = "unfinished notes"
    saved = ok(f.a.put(f.root + "/processing-drafts", json=op(page=page)))
    assert ok(f.a.get(f.root)) == {**initial, "processing_drafts": [saved["page"]]}
    assert f.a.get(activity, headers={"If-None-Match": etag}).status_code == 304
    assert before == published()
    assert ok(f.a.get("/api/researches"))[0]["available"] is True


def test_replacing_a_question_reverts_assistant_changes_but_keeps_parallel_editing(journey):
    f = journey
    material = adopt(f, "grambank:Y1")
    url = f.root + "/processing-drafts"
    page = ok(f.a.put(url, json=op(page=binary(material))))["page"]
    initial = ok(f.a.get(f.root))
    _, ctx, store = writing_task(f.a, f.config, initial, "补充研究说明")
    f.service.command(
        f.owner,
        "edit",
        EditResearch(**edit_payload(initial, notes="助手加入的说明")),
        initial["id"],
        task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
    )
    assert ok(f.a.get(f.root))["notes"] == "助手加入的说明"
    personal = {**binary(material, "Y1-0"), "revision": page["revision"]}
    latest = ok(f.a.put(url, json=op(page=personal)))["page"]
    message = store.summaries(f.owner, initial["id"])[0].editable_message
    replacement = op(event_id=message.event_id, text="先只核对原码")
    response = f.a.post(f.root + "/messages/replace", json=replacement)
    assert response.status_code == 202, response.text
    reopened = ok(f.a.get(f.root))
    assert reopened["notes"] == initial["notes"]
    assert reopened["processing_drafts"] == [latest]


def test_raw_category_types_and_new_references_are_never_silently_merged(journey):
    f = journey
    url = f.root + "/processing-drafts"
    material = adopt(f, "grambank:Y1")
    numeric = binary({**material, "included_codes": [1]})
    boolean = binary({**material, "included_codes": [True]})
    saved = ok(f.a.put(url, json=op(page=numeric)))["page"]
    assert f.a.put(url, json=op(page=boolean)).status_code == 409
    latest = ok(f.a.put(url, json=op(page={**boolean, "revision": saved["revision"]})))["page"]
    assert latest["revision"] == 2
    assert latest["draft"]["input_materials"][0]["included_codes"][0] is True
    for extra, status in (
        ({"input_materials": []}, 400),
        ({"output_material_id": "other"}, 409),
        ({"component_material_ids": ["other"]}, 409),
        ({"reductionId": "other"}, 404),
    ):
        invalid = {**latest, "draft": {**latest["draft"], **extra}}
        assert f.a.put(url, json=op(page=invalid)).status_code == status
    assert ok(f.a.get(f.root))["processing_drafts"] == [latest]
