"""A late calculation keeps its inputs while a continuation reads current adoptions."""

import os
import time
from contextlib import ExitStack, contextmanager
from select import select
from threading import Event

from grammosaic.research import code
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import task
from tests.fixtures.assistant.discussion import Discussion, reading
from tests.fixtures.knowledge import amend, baseline, command, ok, question
from tests.fixtures.workspace import clients as clients

READ = """import csv
from pathlib import Path
groups = {}
for name in ("group", "scope"):
    with open(f"files/{name}.csv") as f:
        groups[name] = "".join(row["category"] for row in csv.DictReader(f))
"""

HANDSHAKE = """
import os
import signal
signal.alarm(60)
os.mkfifo("release")
os.mkfifo("ready")
with open("ready", "w") as ready:
    ready.write(",".join(groups.values()))
    ready.flush()
    with open("release", "rb") as release:
        assert release.read(1) == b"1"
signal.alarm(0)
"""

WRITE = """
for name, labels in groups.items():
    Path(f"outputs/{name}.txt").write_text(labels)
    print(labels)
"""


def _execute(uses, background):
    return dict(
        title="按采用用途核对分类",
        language="python",
        background=background,
        return_stdout=not background,
        code=READ + (HANDSHAKE if background else "") + WRITE,
        files=[
            dict(uses[purpose], name=name + ".csv")
            for purpose, name in (("比较分组", "group"), ("纳入范围", "scope"))
        ],
        science_choices=dict(
            estimand="分类",
            sample_selection="各语言",
            weighting="等权",
            method="逐行核对",
            calculation_inputs=[
                dict(name=n + ".csv", output=n + ".txt") for n in ("group", "scope")
            ],
        ),
    )


@contextmanager
def _during_calculation(lab, log, monkeypatch, request, question_id):
    """Synchronize with the script in its private /work, outside published outputs."""
    executor = lab.service.numerical_executor
    submit = executor.submit_run
    pending = []
    queued = Event()

    def enqueue(owner, rid, row):
        lab.submitted.append(row)
        queued.set()

    def synchronize(run, *args):
        work = code._root(lab.service, run.research_id, run.id) / "work"
        future = submit(run, *args)
        pending.append((work, future))
        return future

    with ExitStack() as stack, monkeypatch.context() as patch:
        patch.setattr(executor, "submit_run", synchronize)
        patch.setattr(lab.runtime, "submit", enqueue)
        release = None
        try:
            parent = log.ask(
                request, inquiry_id=question_id,
                scope=dict(mode="research", target="分组和纳入范围", products=[], forbid=[]),
            )
            run_id = reading(log.requests[-1])["value"]["id"]
            [(work, future)] = pending
            # Only the admitted script may create files in the verified empty checkout.
            deadline = time.monotonic() + 60
            while not (work / "ready").exists():
                if future.done():
                    result = future.result()
                    raise AssertionError(
                        f"Calculation ended before handshake: {result and result.error}"
                    )
                assert time.monotonic() < deadline, "Script did not create handshake pipes"
                time.sleep(0.01)
            ready = os.open(work / "ready", os.O_RDONLY | os.O_NONBLOCK)
            stack.callback(os.close, ready)
            release = os.open(work / "release", os.O_RDWR)
            stack.callback(os.close, release)
            assert select([ready], [], [], 60)[0]
            assert os.read(ready, 64) == b"YYYY,YYYY"
            # The script holds its writer open until released. EOF would also be readable.
            assert not select([ready], [], [], 0)[0]
            assert ok(lab.a.get(lab.root + "/code-runs/" + run_id))["status"] == "running"
            yield parent, run_id
            assert not select([ready], [], [], 0)[0]
        finally:
            if release is not None:
                os.write(release, b"1")
            for work, future in pending:
                future.result(timeout=60)
                for pipe in (work / "ready", work / "release"):
                    pipe.unlink(missing_ok=True)
        assert queued.wait(60)


def test_change_one_adoption_during_background_calculation(action_lab, monkeypatch):
    lab = action_lab
    lab.base = lab.root + "/knowledge"
    log = Discussion(lab)
    q = question(lab, "领属结构")
    original = baseline(lab)
    revised = amend(lab, original, [dict(key=["1"], values={"category": "N"}, reason="改判")])

    def adopt(edition, previous=None, purpose="比较分组"):
        return ok(lab.a.post(lab.base + "/adopt", json=command(q, edition, previous, purpose)))

    group = adopt(original)
    scope = adopt(original, purpose="纳入范围")
    [before] = ok(lab.a.get(lab.base + "/choices"))["questions"]
    old = {e["decision"]["purpose"]: e["complete_file"] for e in before["uses"]}
    request = "后台核对分组和纳入范围。完成时如有改判，按当前采用重算，并说明差异。"
    log.steps = [
        dict(kind="tools", names=["code.execute"]),
        dict(kind="tool", name="code.execute", arguments=_execute(old, True)),
        dict(kind="finish", disposition="wait_background", text="正在后台核对。"),
    ]
    with _during_calculation(lab, log, monkeypatch, request, q["id"]) as (parent, run_id):
        changed = adopt(revised, group)

    [child] = lab.submitted
    assert child["parent_id"] == parent
    assert child["delegated_request"]["text"] == request
    log.steps = [
        dict(
            kind="tools", names=["code.read", "code.artifact", "knowledge.choices", "code.execute"]
        ),
        dict(kind="tool", name="code.read", arguments=dict(run_id=run_id)),
        dict(kind="tool", name="code.artifact", arguments=dict(run_id=run_id, name="group.txt")),
        dict(kind="tool", name="knowledge.choices", arguments=dict(question_id=q["id"])),
    ]
    delivery = "原分组为 YYYY，现改为 YNYY，纳入范围仍为 YYYY。"

    def recalculate(request):
        [selected] = reading(request)["value"]["questions"]
        uses = {e["decision"]["purpose"]: e["complete_file"] for e in selected["uses"]}
        log.steps.append(dict(kind="finish", disposition="deliver", text=delivery))
        return dict(tool="code.execute", arguments=_execute(uses, False))

    log.read = recalculate
    start = len(log.requests)
    resumed = log.run(child)
    assert run_id in log.body(start)
    assert changed["id"] in log.body(start)
    saved, artifact, choices, current = [reading(r)["value"] for r in log.requests[start + 2 :]]
    [selected] = choices["questions"]
    assert selected["id"] == q["id"]
    assert {e["decision"]["purpose"]: e["id"] for e in selected["uses"]} == {
        "比较分组": changed["id"],
        "纳入范围": scope["id"],
    }
    assert current["stdout"].split() == ["YNYY", "YYYY"]
    assert saved["id"] == run_id and saved["status"] == "succeeded"
    assert artifact["content"] == "YYYY"
    assert current["id"] != run_id and current["status"] == "succeeded"
    study = lab.service, lab.owner, lab.research["id"]
    for identity, adoption, labels in [(run_id, group, "YYYY"), (current["id"], changed, "YNYY")]:
        run = code.read_run(*study, identity)
        assert run.stdout.split() == [labels, "YYYY"]
        assert [f.provenance["knowledge_use"]["adoption_id"] for f in run.resolved_files] == [
            adoption["id"],
            scope["id"],
        ]
        path, _ = code.read_artifact(*study, identity, "group.txt")
        assert path.read_text() == labels
    result = task(lab, resumed)["result"]
    assert result["disposition"] == "deliver" and result["text"] == delivery
