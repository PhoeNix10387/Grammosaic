"""Rearranging a paper must not relink evidence to adjacent statements."""

from copy import deepcopy

import pytest
from pydantic import ValidationError

from grammosaic.app.reports import read_report
from grammosaic.assistant.workflows.report_reading import revision_reading
from grammosaic.research.report_content import ReportContentError, ReportDraft, located_parts
from tests.fixtures.assistant.report_author import draft, publish_report, writing_task
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op


def test_ids_are_local_to_one_kind_and_one_occurrence():
    doc = ReportDraft.model_validate(draft("E1"))
    doc.check_origin(None)
    saved = doc.model_dump(mode="json")
    assert [k for k, _ in located_parts(saved)] == [doc.blocks[0].claims[0].id]
    copy = ReportDraft.model_validate(saved)
    copy.check_origin(doc)
    with pytest.raises(ReportContentError):
        copy.check_origin(None)
    with pytest.raises(ReportContentError):
        copy.check_origin(ReportDraft.model_validate(draft("E1")))
    saved["blocks"].append(dict(kind="heading", title="New", id=doc.blocks[0].claims[0].id))
    with pytest.raises(ValidationError, match="each piece ID once"):
        ReportDraft.model_validate(saved)
    saved["blocks"].pop(0)
    saved["blocks"].extend(draft("E1")["blocks"])
    with pytest.raises(ReportContentError):
        ReportDraft.model_validate(saved).check_origin(doc)
    with pytest.raises(ValidationError):
        ReportDraft.model_validate({"title": "Paper", "answer": {"text": "Old layout."}})


def test_reselected_domain_view_has_two_located_originals_without_a_caption():
    from grammosaic.app.report_revisions import _compare_links, _parts, _prose, _revision_links

    document = ReportDraft(title="Sites", blocks=[{
        "kind": "visualization", "visualization_id": "sample-1", "reading": "map",
        "object_keys": ["east"],
    }])
    figure = document.blocks[0]
    before = _parts(document)[figure.id]
    figure.object_keys = ["west"]
    after = _parts(document)[figure.id]
    assert _prose(before) == _prose(after) == "探索视图"
    links = _revision_links({"records": [], "evidence": [], "code_artifacts": []})
    old, new = _compare_links(links(before, after), links(after, before))
    assert (old.change, new.change) == ("removed", "added")
    assert old.target.object_keys == ["east"]
    assert new.target.object_keys == ["west"]
    assert old.target.reading == new.target.reading == "map"


def test_insert_split_move_and_remove_after_manual_change(clients):
    client, _, config = clients
    study = create(client)
    tools, ctx, store = writing_task(client, config, study)
    root = f"/api/researches/{ctx.research_id}/reports"

    def read(rid):
        return read_report(tools.service, ctx.owner, ctx.research_id, rid)

    def save(doc, previous=None):
        result = tools.call(
            ctx, "workspace.report.generate", dict(report=doc, revision_of=previous)
        )
        assert result.status == "ok", result.error
        saved = result.data["value"]
        publish_report(client, tools, ctx, store, saved["report_id"])
        return read(saved["report_id"]), saved

    ref = tools.call(ctx, "workspace.read", {}).result_ref
    doc = draft(ref)
    doc["blocks"][0]["claims"].append(dict(text="需要更多观察。", basis="unknown"))
    doc["blocks"].extend([
        dict(kind="heading", title="另一个问题"),
        dict(kind="example", text="ki ta.", locator="卡 12", language="模拟语言",
             basis="inference", translation="我的屋子。", evidence_refs=[ref]),
    ])
    original, _ = save(doc)
    paragraph, heading, example = original.materials.narrative["blocks"]
    a, b = paragraph["claims"]
    before = a["text"]
    manual = client.post(
        f"{root}/{original.id}/text",
        json=op(path=a["id"], field="text", before=before, after="已核对问题。"),
    )
    assert manual.status_code == 200, manual.text
    hand = read(manual.json())
    edited = deepcopy(hand.materials.narrative)
    still, moved = edited["blocks"][0]["claims"]
    edited["blocks"] = [
        dict(kind="heading", title="文献与方法"), example,
        dict(paragraph, claims=[still]), heading, dict(kind="paragraph", claims=[moved]),
    ]
    ctx.results.clear()
    updated, _ = save(edited, hand.id)
    assert updated.edition.manual_fields == {a["id"]: ["text"]}
    assert b["id"] in updated.edition.moved_paths
    assert example["id"] in updated.edition.moved_paths
    assert a["id"] not in updated.edition.changed_paths
    assert before in read(original.id).html
    data = revision_reading(dict(narrative=updated.materials.narrative))
    parts = data["passages"]
    assert parts[a["id"]]["paragraph"] == paragraph["id"]
    assert parts[b["id"]]["paragraph"] != paragraph["id"]
    assert [k for k, v in parts.items() if v.get("evidence_refs")] == [example["id"], a["id"]]
    assert parts[a["id"]]["text"] == "已核对问题。"
    rewritten = deepcopy(updated.materials.narrative)
    rewritten["blocks"][2:] = [dict(kind="paragraph", claims=[
        dict(text="重新合写，尚无引用。", basis="unknown"),
    ])]
    merged, receipt = save(rewritten, updated.id)
    assert receipt.get("revision_review")
    assert set(merged.edition.removed_paths) == {a["id"], b["id"], heading["id"]}
    assert not merged.edition.manual_fields
    assert merged.materials.narrative["blocks"][-1]["claims"][0]["evidence_refs"] == []
    response = client.get(f"{root}/{updated.id}/changes/{merged.id}")
    assert response.status_code == 200, response.text
    delta = {v["path"]: v for v in response.json()["changes"]}
    assert delta[a["id"]]["before"] == "已核对问题。\n" + a["qualification"]
    assert delta[a["id"]]["after"] == ""
    assert delta[a["id"]]["disposition"] == "removed"
    assert sum(c["disposition"] == "added" for c in delta.values()) == 1
    assert example["id"] not in delta
    assert read(hand.id).edition.manual_fields == {a["id"]: ["text"]}
