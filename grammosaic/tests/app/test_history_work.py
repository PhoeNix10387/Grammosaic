"""Chronological reading of completed work, with and without a discussion."""

from grammosaic.research.objects import TransformMaterials
from grammosaic.research.transforms import execute
from tests.fixtures.assistant.report_author import writing_task
from tests.fixtures.data.code_foundation import code_foundation as code_foundation
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study
from tests.fixtures.inquiry import ok, save
from tests.fixtures.parallel_materials import adopt, read, scope, unknown_present
from tests.fixtures.research_journey import journey as journey
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import op


def turns(client, root, **params):
    return ok(client.get(root + "/history/turns", params=params))["turns"]


def test_save_wals_binary_without_messages_reopens_its_own_version(foundation_app):
    client, service = foundation_app
    _, root, _, materials = setup_study(client, service, ["wals:81A"])
    original = materials["wals:81A"]
    before = turns(client, root)
    command = op(
        input_variable_ids=[original["id"]],
        name="81A 主宾动 SOV",
        method={"kind": "binary", "selected_codes": ["81A-1"]},
    )
    saved = ok(client.post(root + "/materials/transform", json=command))
    assert ok(client.post(root + "/materials/transform", json=command)) == saved
    material = saved["material"]
    (summary,) = ok(client.post(root + "/materials/readings", json=[material["adoption"]]))
    assert not summary["source_declaration"]
    assert summary["interpretation"] == "按保存的加工规则判读"
    assert not summary.get("basis")
    timeline = turns(client, root)
    assert len(timeline) == len(before) + 1
    (event,) = turns(client, root, query="SOV")
    (source,) = event["sources"]
    assert source["title"] == material["name"]
    assert source["ref"] == {"kind": "material", "id": material["id"]}
    assert source["target"] == {**source["ref"], "version": material["adoption"]["digest"]}
    assert source["work_label"] == "保存衍生测量"
    assert source["base_materials"] == [{
        "title": original["name"],
        "target": {"kind": "material", "id": original["id"],
                   "version": original["adoption"]["digest"]},
    }]
    assert any(
        turn["id"] == event["id"] for turn in turns(client, root, query=original["name"])
    )
    assert event["at"] and not event["question_ids"] and "outcome" not in event
    assert ok(client.get(source["read"]))["material"]["adoption"] == material["adoption"]
    # Exploration and draft edits can save internal samples, never a research event.
    ok(client.post(root + "/exploration/read", json={"variables": [material["id"]]}))
    ok(
        client.put(
            root + "/processing-drafts",
            json=op(
                page={
                    "id": "still-editing",
                    "title": "临时加工",
                    "material_ids": [material["id"]],
                    "mode": "transform",
                    "draft": {"editor": "incomplete"},
                }
            ),
        )
    )
    assert turns(client, root) == timeline

    # A later change of the source material cannot silently rewrite a derivation.
    changed = ok(client.post(
        root + "/materials/categories",
        json=op(material_id=original["id"], included_codes=["81A-1"]),
    ))["materials"][0]
    assert changed["adoption"] != original["adoption"]
    saved_again = next(t for t in turns(client, root) if t["id"] == event["id"])
    assert saved_again["sources"][0]["base_materials"] == source["base_materials"]
    frozen = source["base_materials"][0]["target"]
    reading = ok(client.get(
        root + "/materials/" + frozen["id"] + "/interpretation",
        params={"adoption_digest": frozen["version"]},
    ))
    assert reading["material"]["adoption"] == original["adoption"]
    assert reading["material"]["included_codes"] is None


def test_scope_names_are_specific_to_the_saved_version_and_optional(foundation_app, monkeypatch):
    client, service = foundation_app
    _, root, _, materials = setup_study(client, service, ["wals:81A"])
    original = materials["wals:81A"]
    narrowed = ok(client.post(
        root + "/materials/scope",
        json=op(material_ids=[original["id"]],
                scope={"kind": "language", "excluded_family_roots": ["sino1245"]}),
    ))["materials"][0]
    url = root + "/materials/" + original["id"] + "/interpretation"
    query = {"adoption_digest": narrowed["adoption"]["digest"]}
    versions = [original["adoption"], narrowed["adoption"]]
    before, after = ok(client.post(root + "/materials/readings", json=versions))
    assert "scope_labels" not in before
    assert after["scope_labels"] == {"sino1245": "Sino-Tibetan"}
    assert ok(client.get(url, params=query))["scope_labels"] == after["scope_labels"]

    def unavailable(database):
        if database == "glottolog":
            raise FileNotFoundError
        return original_open(database)

    foundation = service.evidence.foundation
    original_open = foundation.open
    monkeypatch.setattr(foundation, "open", unavailable)
    saved = ok(client.get(url, params=query))
    assert "scope_labels" not in saved
    assert saved["material"] == after["material"]
    assert saved["material"]["scope"]["excluded_family_roots"] == ["sino1245"]


def test_material_changes_do_not_duplicate_adoption_or_rebind_old_questions(journey):
    f = journey
    original = adopt(f, "grambank:Y1")
    before = turns(f.a, f.root)
    unknown_present(f, original)
    changes = turns(f.a, f.root)
    assert len(changes) == len(before) + 1
    (changed,) = changes[0]["sources"]
    (note,) = changes[0]["notes"]
    assert note["record_id"].startswith("adoption-change:")
    assert changed["target"]["version"] != original["adoption"]["digest"]
    assert f.b.get(changed["read"]).status_code == 404
    current = ok(f.a.get(changed["read"]))["material"]
    new = scope(f, current, {"kind": "language", "family_roots": ["__unknown__"]})
    assert len(turns(f.a, f.root)) == len(changes) + 1
    assert ok(f.a.get(changed["read"]))["material"] == current

    def attach(material, title):
        return save(
            f.a,
            f.root,
            {
                "kind": "question",
                "text": title,
                "material_uses": [{"adoption": material["adoption"], "purpose": title}],
            },
        )

    old_question = attach(current, "旧解释")
    new_question = attach(new, "新范围")
    old_work = turns(f.a, f.root, question_id=old_question["id"])
    assert len(old_work) == 2
    assert old_work[-1]["id"] == changes[0]["id"]
    assert old_work[-1]["sources"][0]["current_uses"][0]["purpose"] == "旧解释"
    new_work = turns(f.a, f.root, question_id=new_question["id"])
    assert len(new_work) == 2 and new_work[-1]["id"] != changes[0]["id"]
    assert new_work[-1]["sources"][0]["target"]["version"] == new["adoption"]["digest"]


def test_freeze_but_not_preview_or_read_retains_one_design(journey):
    f = journey
    material = adopt(f, "grambank:Y1")
    before = turns(f.a, f.root)
    read(f, [material])
    command = {"uses": [{"label": "原编码共同样本", "material_ids": [material["id"]]}]}
    endpoint = f.root + "/samples/form"
    preview = ok(f.a.post(endpoint, json=command))
    assert turns(f.a, f.root) == before
    freeze = {**command, "mode": "freeze", "preview_id": preview["preview_id"]}
    frozen = ok(f.a.post(endpoint, json=freeze))
    saved = turns(f.a, f.root)
    assert len(saved) == len(before) + 1
    (event,) = turns(f.a, f.root, query="原编码共同样本")
    (note,) = event["notes"]
    assert note["kind"] == "sample_design" and event["at"]
    assert note["links"][0]["target"] == {
        "kind": "common_sample",
        "id": frozen["joint"]["sample_ref"],
        "design_ref": frozen["design_ref"],
        "sample_reading": {"weighting": frozen["joint"]["weighting"]},
    }
    assert ok(f.a.post(endpoint, json=freeze)) == frozen
    assert (
        ok(f.a.post(endpoint, json={"mode": "read", "design_ref": frozen["design_ref"]})) == frozen
    )
    assert turns(f.a, f.root) == saved
    use = frozen["uses"][0]
    target = {
        "kind": "common_sample",
        "id": use["sample_ref"],
        "sample_reading": {"weighting": use["weighting"], "design": use["selection"]["design"]},
    }
    linked = save(
        f.a,
        f.root,
        {
            "kind": "question",
            "text": "这个样本纳入了谁？",
            "evidence_uses": [{"target": target, "purpose": "复核共同范围"}],
        },
    )
    _, formation = turns(f.a, f.root, question_id=linked["id"])
    (current,) = formation["notes"][0]["links"][0]["current_uses"]
    assert current["reading"] == target
    assert current["purpose"] == "复核共同范围"


def test_observation_history_keeps_exact_original_on_detach(foundation_app):
    client, service = foundation_app
    _, root, _, materials = setup_study(client, service, ["wals:81A"])
    material = materials["wals:81A"]
    data = ok(
        client.post(root + "/exploration/read", json={"variables": [material["id"]], "limit": 20})
    )
    rows = [row for row in data["observations"] if row["status"] == "usable"]

    def attach(row, purpose):
        address = {key: row[key] for key in ("object_key", "observation_id", "ordinal")}
        address["column_id"] = row.get("column_id") or row["variable_id"]
        target = dict(
            kind="observation", id=data["descriptive"]["sample_ref"], source_record=address
        )
        use = dict(target=target, role="challenge", purpose=purpose)
        return save(client, root, dict(kind="question", text=purpose, evidence_uses=[use]))

    first = attach(rows[0], "核对第一种例外")
    other = attach(rows[1], "核对第二种例外")

    def address(question):
        target = question["content"]["evidence_uses"][0]["target"]
        return {key: value for key, value in target.items() if value is not None}

    target = address(first)
    question, initial = turns(client, root, question_id=first["id"])
    (source,) = initial["sources"]
    assert source["target"]["version"] == material["adoption"]["digest"]
    readings = {u["question_id"]: u["reading"]["location"] for u in source["current_uses"]}
    assert readings == {first["id"]: target, other["id"]: address(other)}
    assert question["notes"][0]["links"][0]["target"]["location"] == target
    removed = save(client, root, {**first["content"], "evidence_uses": []}, first)
    detached, question, initial = turns(client, root, question_id=first["id"])
    (note,) = detached["notes"]
    assert note["edition"]["version"] == str(removed["version"])
    (link,) = note["links"]
    assert link["removed"] and link["role"] == "challenge"
    assert link["target"]["location"] == target
    assert not link.get("current_uses") and not question["notes"][0]["links"][0].get("current_uses")
    (remaining,) = initial["sources"][0]["current_uses"]
    assert remaining["question_id"] == other["id"]
    original = ok(client.post(root + "/evidence/trace", json=link["target"]["location"]))[
        "original"
    ]
    (row,) = original["value"]["observations"]
    assert row["raw_code"] == rows[0]["raw_code"]
    assert row["observation_id"] == rows[0]["observation_id"]


def test_same_analysis_distinct_rows_have_their_own_current_uses(saved_csv):
    client, _, _, rid, run, _ = saved_csv
    root = "/api/researches/" + rid
    analysis = ok(client.post(root + "/analyses", json=op(title="同题", code_run_ids=[run.id])))

    def use(index, purpose):
        table = dict(run_id=run.id, artifact_name="data.csv", row_indices=[index])
        return dict(analysis_id=analysis["id"], purpose=purpose, role="challenge", table=table)

    first, second = use(0, "第一个反例"), use(1, "第二个反例")
    question = save(client, root, dict(kind="question", text="主宾动？", uses=[first, second]))
    another = save(
        client, root, dict(kind="question", text="宾主动？", uses=[use(0, "另一个问题")])
    )
    history = turns(client, root, question_id=question["id"])
    reordered = save(
        client, root, dict(kind="question", text="是主宾动吗？", uses=[second, first]), question
    )
    assert [t["id"] for t in turns(client, root, question_id=question["id"])] == [
        t["id"] for t in history
    ]
    save(client, root, {**reordered["content"], "uses": [second]}, reordered)
    new, old, production = turns(client, root, question_id=question["id"])
    (removed,) = new["notes"][0]["links"]
    assert removed["removed"] and removed["target"]["row_indices"] == [0]
    assert [u["question_id"] for u in removed["current_uses"]] == [another["id"]]
    (a, b) = old["notes"][0]["links"]
    assert a["current_uses"] == removed["current_uses"]
    assert [u["question_id"] for u in b["current_uses"]] == [question["id"]]
    (source,) = production["sources"]
    assert source["ref"] == {"kind": "code", "id": run.id}
    assert {
        use["question_id"]: use["reading"]["row_indices"] for use in source["current_uses"]
    } == {another["id"]: [0], question["id"]: [1]}
    whole = save(
        client,
        root,
        dict(
            kind="question",
            text="整个分析支持哪些判断？",
            uses=[dict(analysis_id=analysis["id"], purpose="检查整体")],
        ),
    )
    _, production = turns(client, root, question_id=whole["id"])
    usages = production["sources"][0]["current_uses"]
    (broad,) = [item for item in usages if item["question_id"] == whole["id"]]
    assert broad["reading"] == {"kind": "analysis", "id": analysis["id"]}
    assert len(usages) == 3
    # Reordering a set of rows is not a new claim or a second acquisition.
    small = use(0, "两行一起核查")
    small["table"]["row_indices"] = [1, 0]
    pair = save(client, root, dict(kind="question", text="两行是否一致？", uses=[small]))
    latest = turns(client, root, question_id=pair["id"])
    small["table"]["row_indices"] = [0, 1]
    save(client, root, {**pair["content"], "uses": [small]}, pair)
    earlier = turns(client, root, question_id=pair["id"])
    assert [row["id"] for row in latest] == [row["id"] for row in earlier]
    (link,) = earlier[0]["notes"][0]["links"]
    assert link["target"]["row_indices"] == [1, 0]
    assert [u["question_id"] for u in link["current_uses"]] == [pair["id"]]


def test_upload_retries_keep_one_original_and_its_pinned_row(clients):
    client, _, _ = clients
    root = "/api/researches/" + ok(client.post("/api/researches", json=op()))["id"]
    params = op(filename="例外.csv", purpose="data")

    def upload():
        return ok(
            client.post(
                root + "/files",
                params=params,
                content=b"id,order\n001,OV\n002,VO\n",
                headers={"Content-Type": "application/octet-stream"},
            )
        )

    item = upload()
    assert upload() == item
    (original,) = turns(client, root)
    (source,) = original["sources"]
    target = {"kind": "upload", "id": item["id"], "version": item["sha256"]}
    assert source["target"]["location"] == target
    row = {**target, "row_indices": [1]}
    question = save(
        client,
        root,
        {
            "kind": "question",
            "text": "都为 OV 吗？",
            "evidence_uses": [{"target": row, "purpose": "核对 VO", "role": "challenge"}],
        },
    )
    _, original = turns(client, root, question_id=question["id"])
    (use,) = original["sources"][0]["current_uses"]
    assert use["reading"]["location"] == row


def test_assistant_save_retries_and_rationale_belong_to_one_discussion(foundation_app):
    client, service = foundation_app
    _, root, _, materials = setup_study(client, service, ["wals:81A"])
    before = turns(client, root)
    research = ok(client.get(root))
    tools, ctx, _ = writing_task(client, service.config, research, question="请保存主宾动。")
    command = TransformMaterials(
        **op(
            input_variable_ids=[materials["wals:81A"]["id"]],
            name="助手测量",
            method={"kind": "binary", "selected_codes": ["81A-1"]},
            operation_basis={"reason": "区分主宾动和其他语序"},
        )
    )
    try:
        for _ in range(2):
            execute(
                service,
                ctx.owner,
                research["id"],
                command,
                task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
            )
        saved = turns(client, root)
        assert len(saved) == len(before) + 1
        (discussion,) = turns(client, root, query="助手测量")
        assert any(s["ref"]["kind"] == "message" for s in discussion["sources"])
        (material,) = [s for s in discussion["sources"] if s["ref"]["kind"] == "material"]
        assert material["title"] == "助手测量" and material["task_id"] == ctx.task_id
        (reason,) = discussion["notes"]
        assert reason["record_id"].startswith("operation:")
        plan = {"uses": [{"label": "助手冻结", "material_ids": [material["ref"]["id"]]}]}
        preview = tools.call(ctx, "exploration.form", plan)
        assert preview.status == "ok", preview.error
        assert turns(client, root) == saved
        freeze = dict(plan, mode="freeze", preview_id=preview.data["value"]["preview_id"])
        sealed = tools.call(ctx, "exploration.form", freeze)
        assert sealed.status == "ok", sealed.error
        (joined,) = turns(client, root, query="助手冻结")
        assert joined["id"] == discussion["id"]
        (design,) = [n for n in joined["notes"] if n["kind"] == "sample_design"]
        assert design["actor"] == "assistant" and design["id"] == sealed.data["value"]["design_ref"]
    finally:
        tools.close()
