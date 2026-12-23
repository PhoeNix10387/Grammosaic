"""Only the affected purpose competes. Immutable analysis inputs survive a late finish."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

from grammosaic.research import code
from tests.fixtures.analysis_runs import wait_for_code
from tests.fixtures.knowledge import (  # noqa: F401
    amend,
    baseline,
    command,
    new_study,
    ok,
    question,
    read,
    run,
    study,
)
from tests.fixtures.workspace import op


def simultaneous(*requests):
    gate = Barrier(len(requests), timeout=15)

    def send(f, route, body):
        gate.wait()
        return f.a.post(f.base + route, json=body)

    with ThreadPoolExecutor(len(requests)) as pool:
        results = [pool.submit(send, *args) for args in requests]
        return [r.result(timeout=30) for r in results]


def test_protected_shared_editions_independent_questions_and_stale_replies(study):  # noqa: F811
    f = study
    g = new_study(f)
    source = baseline(f)
    second = amend(f, source, [dict(key=["0"], values={"category": "N"}, reason="局部异说")])
    body = op(entries=[dict(id=item["id"], include="note") for item in [source, second]])
    one, two = simultaneous((f, "/retain", body), (f, "/retain", body))
    assert ok(one) == ok(two)
    personal = ok(f.a.post(f.base + "/find", json={"collection": "personal"}))
    assert personal["total"] == 2
    here, there = [ok(g.a.post(g.base + "/copy", json=op(id=item["id"]))) for item in ok(one)]
    q, p = question(f, "原问题"), question(g, "另一问题")
    choose = command(q, source)
    local, repeat, remote = simultaneous(
        (f, "/adopt", choose), (f, "/adopt", choose), (g, "/adopt", command(p, there))
    )
    assert ok(local) == ok(repeat)
    assert ok(remote)["decision"]["edition_id"] == there["id"]
    previous = ok(local)
    candidates = [command(q, second, previous), command(q, None, previous)]
    results = simultaneous(*[(f, "/adopt", req) for req in candidates])
    assert sorted(i.status_code for i in results) == [200, 409]
    winner = next(ok(i) for i in results if i.status_code == 200)
    losing = next(
        req for req, result in zip(candidates, results, strict=True) if result.status_code == 409
    )
    assert f.a.post(f.base + "/adopt", json=losing).status_code == 409
    assert f.a.post(f.base + "/adopt", json=command(q, here, winner)).status_code == 404
    for context, expected in [(f, winner), (g, ok(remote))]:
        view = ok(context.a.get(context.base + "/choices"))
        (item,) = view["questions"][0]["uses"]
        assert item["id"] == expected["id"]
        edition_id = expected["decision"].get("edition_id")
        assert item["decision"].get("edition_id") == edition_id
        if edition_id:
            assert item["edition"]["id"] == edition_id
        else:
            assert "edition" not in item and "complete_file" not in item

    # Exercise the other outcome as well, regardless of which request won.
    next_edition = None if winner["decision"].get("edition_id") else second
    changed = ok(f.a.post(f.base + "/adopt", json=command(q, next_edition, winner)))
    (updated,) = ok(f.a.get(f.base + "/choices"))["questions"][0]["uses"]
    assert updated["id"] == changed["id"]
    assert updated["decision"].get("edition_id") == (next_edition and next_edition["id"])
    assert ("complete_file" in updated) is bool(next_edition)


def test_late_calculation_keeps_the_old_table_without_reverting_a_decision(study, monkeypatch):  # noqa: F811
    f = study
    q = question(f, "同一类别的语言")
    a = baseline(f)
    b = amend(f, a, [dict(key=["1"], values={"category": "N"}, reason="原文例外")])
    chosen = ok(f.a.post(f.base + "/adopt", json=command(q, a)))
    waiting, release = Event(), Event()
    invoke = code._invoke

    def after_binding(*args, **kwargs):
        waiting.set()
        assert release.wait(20)
        return invoke(*args, **kwargs)

    monkeypatch.setattr(code, "_invoke", after_binding)
    script = """import csv
from pathlib import Path
rows = list(csv.DictReader(open('files/edition.csv')))
Path('outputs/groups.txt').write_text(''.join(r['category'] for r in rows))
"""

    def calculate(version):
        mount = read(f, version)["table"]["complete_file"]
        return run(f, script, [dict(mount, name="edition.csv")], background=True)

    state = f.service, f.owner, f.id
    try:
        early = calculate(a)
        assert early.background and waiting.wait(15)
        switched = ok(f.a.post(f.base + "/adopt", json=command(q, b, chosen)))
    finally:
        release.set()
    for job, expected in [(early, "YYYY"), (calculate(b), "YNYY")]:
        done = wait_for_code(state, job)
        assert done.status == "succeeded", (done.error, done.stderr)
        path, _ = code.verified_artifact(*state, done.id, "groups.txt")
        assert path.read_text() == expected
        (current,) = ok(f.a.get(f.base + "/choices"))["questions"][0]["uses"]
        assert current["id"] == switched["id"]
        assert current["decision"]["edition_id"] == b["id"]
