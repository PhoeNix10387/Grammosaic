"""Queued work binds the precise selected reading. Another copy cannot replace it."""

import json

import pytest

from grammosaic.research import code
from tests.fixtures.data.code_foundation import code_foundation as code_foundation
from tests.fixtures.parallel_materials import adopt, duplicate, ok, unknown_present
from tests.fixtures.research_journey import journey as journey
from tests.fixtures.workspace import ManualExecutor, op


def _form(f, readings, **extra):
    return f.a.post(
        f.root + "/samples/form",
        json={
            "uses": [
                {"label": "observations", "material_ids": [m["id"] for m in readings]},
                {"label": "primary", "material_ids": [readings[0]["id"]]},
            ],
            **extra,
        },
    )


def test_common_sample_cannot_silently_change_same_source_reading(journey):
    f = journey
    first = adopt(f, "grambank:Y1")
    alternative = duplicate(f, first)
    readings = [first, alternative]
    preview = ok(_form(f, readings))
    assert preview["joint"]["members"] == 4
    unknown_present(f, alternative)
    stale = _form(f, readings, mode="freeze", preview_id=preview["preview_id"])
    assert stale.status_code == 409, stale.text
    frozen = ok(_form(f, readings, mode="freeze"))
    assert [u["members"] for u in frozen["uses"]] == [2, 4]
    joint = ok(
        f.a.post(
            f.root + "/samples/read",
            json={
                "sample_ref": frozen["joint"]["sample_ref"],
            },
        )
    )
    columns = joint["columns"]
    left, right = (columns[m["id"]] for m in readings)
    assert left["definition"] == right["definition"]
    assert left["adoption"] != right["adoption"]
    assert left["interpretations"] != right["interpretations"]
    assert _form(f, [first, first]).status_code == 422


@pytest.mark.parametrize("change_primary", [False, True])
def test_delayed_execution_and_repeat_use_the_original_reading(journey, change_primary):
    f = journey
    first = adopt(f, "grambank:Y1")
    other = duplicate(f, first)
    before = ok(_form(f, [first]))
    frozen = ok(_form(f, [first], mode="freeze", preview_id=before["preview_id"]))
    service, owner, study = f.service, f.owner, f.research["id"]
    service.numerical_executor = queue = ManualExecutor()
    request = code.CodeCommand(
        **op(
            title="Read the exact sample",
            language="python",
            background=True,
            files=[frozen["joint"]["mount"]],
            code="""import json
from pathlib import Path
data = json.loads(Path(json.loads(Path('files.json').read_text())[0]['path']).read_text())
Path('outputs/reading.json').write_text(json.dumps(dict(
    count=len(data['members']), identity=data['sample_ref'], columns=data['columns'],
    values=[m['values'] for m in data['members']]
)))
""",
        )
    )
    queued = code.execute(service, owner, study, request)
    assert queued.status == "queued"
    assert code.execute(service, owner, study, request).id == queued.id
    assert len(queue.jobs) == 1
    unknown_present(f, first if change_primary else other)
    new = ok(_form(f, [first], mode="freeze"))
    assert new["joint"]["members"] == (2 if change_primary else 4)
    assert (new["joint"]["sample_ref"] != frozen["joint"]["sample_ref"]) == change_primary
    assert queue.run().status == "succeeded"

    def result(run_id):
        saved, _ = code.read_artifact(service, owner, study, run_id, "reading.json")
        return json.loads(saved.read_bytes())

    reading = result(queued.id)
    assert reading["identity"] == frozen["joint"]["sample_ref"]
    assert reading["count"] == len(reading["values"]) == 4
    assert list(reading["columns"]) == [first["id"]]
    assert reading["columns"][first["id"]]["adoption"] == first["adoption"]
    again = code.execute(
        service,
        owner,
        study,
        code.CodeCommand(**op(title="Repeat", language="python", repeat_run_id=queued.id)),
    )
    assert again.status == "succeeded" and again.id != queued.id
    assert result(again.id) == reading == result(queued.id)
