"""Check actual continuous-thread requests, replacing only the model provider."""

from types import SimpleNamespace

from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.discussion import Discussion, context, reading
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study
from tests.fixtures.knowledge import amend, baseline, command, ok, question
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import op


def test_edition_changes_and_releases_follow_only_the_current_question_and_use(action_lab):
    lab = action_lab
    lab.base = lab.root + "/knowledge"
    log = Discussion(lab)
    left, right = question(lab, "领属结构"), question(lab, "亲属关系")
    original = baseline(lab)

    def choose(subject, edition, previous=None, purpose="比较分组"):
        return ok(
            lab.a.post(lab.base + "/adopt", json=command(subject, edition, previous, purpose))
        )

    first = choose(left, original)
    scope = choose(left, original, purpose="纳入范围")
    other = choose(right, original)
    parent = log.ask("按已采用的判据检查。", inquiry_id=left["id"])
    choices = context(log.requests[-1])["inquiry"]["knowledge_choices"]
    reader = choices["read"]
    assert reader == {"tool": "knowledge.choices", "arguments": {"question_id": left["id"]}}
    assert [use["decision_id"] for use in choices["uses"]] == [first["id"], scope["id"]]
    assert other["id"] not in log.body(-1)
    assert "complete_file" not in log.body(-1)

    revised = amend(lab, original, [dict(key=["1"], values={"category": "N"}, reason="原注")])
    current = choose(left, revised, first)
    log.compact = True
    parent = log.ask("现在各用哪一版？", parent_id=parent)
    log.compact = False
    parent = log.ask("再核对一次。", parent_id=parent)
    for i in (-2, -1):
        sent = log.body(i)
        assert all(e["id"] in sent for e in (original, revised, scope, current))
        assert first["id"] not in sent and other["id"] not in sent
        assert "complete_file" not in sent

    released = choose(left, None, current)
    parent = log.ask("这次呢？", parent_id=parent)
    sent = log.body(-1)
    assert released["id"] in sent and "released" in sent
    assert revised["id"] not in sent and current["id"] not in sent
    log.lose = True
    parent = log.ask("重看所用的材料。", parent_id=parent)
    recovered = context(log.requests[-1])["inquiry"]["knowledge_choices"]
    assert recovered["read"] == reader
    assert recovered["uses"] == [
        dict(purpose="比较分组", decision_id=released["id"], edition_id=None, status="released"),
        dict(
            purpose="纳入范围", decision_id=scope["id"], edition_id=original["id"], status="adopted"
        ),
    ]

    log.steps = [
        {"kind": "tools", "names": [reader["tool"]]},
        {"kind": "tool", "name": reader["tool"], "arguments": reader["arguments"]},
    ]
    parent = log.ask("打开本题采用详情。", parent_id=parent)
    [opened] = reading(log.requests[-1])["value"]["questions"]
    assert opened["id"] == left["id"]
    released_use, adopted_use = opened["uses"]
    assert "complete_file" not in released_use
    assert adopted_use["complete_file"]["adoption_id"] == scope["id"]

    log.ask("切换研究问题。", parent_id=parent, inquiry_id=right["id"])
    sent = log.body(-1)
    assert other["id"] in sent and scope["id"] not in sent and released["id"] not in sent
    assert "纳入范围" not in sent


def test_compaction_recovers_changed_working_copy_beside_original(foundation_app, monkeypatch):
    client, service = foundation_app
    study, root, owner, materials = setup_study(client, service, ["grambank:GB020"])
    runtime = client.app.state.assistant
    monkeypatch.setattr(runtime, "submit", lambda *args: None)
    monkeypatch.setattr(runtime, "client_factory", runtime.client_factory)
    log = Discussion(SimpleNamespace(runtime=runtime, service=service, owner=owner), study)
    original = materials["grambank:GB020"]["adoption"]
    parent = log.ask("看原表。", references=[dict(kind="material", material_id=original["id"])])
    working = ok(
        client.post(
            root + "/materials/categories",
            json=op(material_id=original["id"], included_codes=["GB020-0"]),
        )
    )["materials"][0]["adoption"]
    assert working != original
    log.compact = True
    parent = log.ask("核对原口径。", parent_id=parent)
    log.compact = False
    parent = log.ask("现在和原来有何不同？", parent_id=parent)
    log.lose = True
    parent = log.ask("再核对两次选择。", parent_id=parent)
    for i in (-3, -2, -1):
        sent = log.body(i)
        assert "previous_subject" in sent and original["digest"] in sent
        assert "revised_since_reference" in sent and working["digest"] in sent
    log.ask("还有什么要注意？", parent_id=parent)
    assert "revised_since_reference" not in log.body(-1)
