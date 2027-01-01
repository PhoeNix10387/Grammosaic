"""Keep each passage's readings and warnings separate, even within one calculation."""

import json
from io import BytesIO
from zipfile import ZipFile

import pytest
from research_methods import method_references

from grammosaic.assistant.tasks.replacement import replace_message
from grammosaic.assistant.tasks.store import ReplaceUserMessage
from grammosaic.storage.workspace import ReportRow
from tests.fixtures.assistant.report_author import publish_report, writing_task
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op

PROGRAM = r"""
from research_methods.results import save_results
open("outputs/rates.csv", "w").write("x,n,d\n0.11,11,100\n0.22,22,100\n0.33,33,100\n0.44,44,100\n")
items = [
    dict(key=k, kind="rate", label=k, scope="Example sample", method="ratio",
         source=dict(file="rates.csv", rows=[i]),
         fields=dict(point="x", numerator="n", denominator="d"), interval_status="not_requested")
    for i, k in enumerate(["north", "south", "east", "west"])
]
for name, group in (("rates", items[:3]), ("west", items[3:])):
    save_results(f"outputs/{name}.science.json", title=name, items=group,
                 unassigned=[dict(affects="membership", message=f"Check {name} coverage")])
"""


def _supplement(client, root, identity):
    url = f"{root}/{identity}/handover"
    plan = client.get(url).raise_for_status().json()
    response = client.post(
        url,
        json=dict(
            fingerprint=plan["fingerprint"], kind="supplement", selected=[], confirmation=False
        ),
    ).raise_for_status()
    with ZipFile(BytesIO(response.content)) as archive:
        return json.loads(archive.read("tables.json"))


def _check_readings(delivery, left, right, methods):
    """The complete contribution of one passage must come from a single edition."""
    delivered, frozen, supplement = delivery
    blocks, evidence, results = [], {}, {}
    for index, source in enumerate((left, right)):
        block = source["narrative"]["blocks"][index]
        blocks.append(block)
        (claim,) = block["claims"]
        refs = {*claim["evidence_refs"], *claim["method_references"]}
        evidence.update({e["reference"]: e for e in source["evidence"] if e["reference"] in refs})
        (result,) = (r for r in source["science"]["results"] if claim["id"] in r["uses"])
        results[claim["id"]] = result
    assert frozen["narrative"]["blocks"] == blocks
    assert len(frozen["evidence"]) == len(evidence) == 4
    assert {e["reference"]: e for e in frozen["evidence"]} == evidence
    assert len(frozen["science"]["results"]) == len(results) == 2
    assert {item["uses"][0]: item for item in frozen["science"]["results"]} == results
    (calculation,) = frozen["science"]["calculations"]
    manifests = {r["manifest"] for r in results.values()}
    assert set(calculation["artifacts"]) == manifests | {"rates.csv"}
    messages = {f"Check {name.removesuffix('.science.json')} coverage" for name in manifests}
    assert sorted(issue["message"] for issue in calculation["unassigned"]) == sorted(messages)
    for message in ("Check rates coverage", "Check west coverage"):
        assert (message in delivered["html"]) == (message in messages)
        assert (message in str(supplement["sections"])) == (message in messages)
    assert supplement["edition"]["number"] == delivered["edition"]["number"] == 2
    for method, key in zip(methods, ("north", "south", "east", "west"), strict=True):
        included = method["url"] in evidence
        assert (f"Rate for {key}." in delivered["html"]) == included
        assert (method["url"] in delivered["html"]) == included
        assert (key in str(supplement["sections"])) == included
    (table,) = (s for s in supplement["sections"] if s["title"] == "计算详表")
    assert len(table["rows"]) == len(results)
    rows = [dict(zip(table["columns"], row, strict=True)) for row in table["rows"]]
    for block in blocks:
        (claim,) = block["claims"]
        item = results[claim["id"]]["item"]
        (row,) = (r for r in rows if claim["text"] in r["正文位置"])
        assert item["label"] in row["项目"]
        assert str(item["values"]["point"]) in row["原始读数"]


@pytest.mark.parametrize("decision", ["accept", "decline"])
def test_local_decision_preserves_evidence_by_passage(clients, decision, monkeypatch):
    client, _, config = clients
    study = create(client)
    root = f"/api/researches/{study['id']}/reports"
    tools, ctx, store = writing_task(client, config, study, question="请分别交付论文与讲义。")

    def call(tool, **args):
        result = tools.call(ctx, tool, args)
        assert result.status == "ok", result.error
        return result

    def generate(**args):
        return call("workspace.report.generate", **args).data["value"]["report_id"]

    def materials(identity):
        with tools.service.database.session() as session:
            return session.get(ReportRow, identity).payload["materials"]

    def delivery(identity):
        preview = client.get(f"{root}/{identity}").raise_for_status().json()
        return preview, materials(identity), _supplement(client, root, identity)

    run = call("code.execute", language="python", title="Rates", code=PROGRAM).data["value"]
    assert run["status"] == "succeeded", run
    methods = method_references.method_references(
        "sampling-diversity", "bootstrap", "unit-weighting", "blocked-validation"
    )

    def citation(key, method):
        manifest = "west.science.json" if key == "west" else "rates.science.json"
        ref = call("code.artifact", run_id=run["id"], name=manifest, result_keys=[key]).result_ref
        return dict(evidence_refs=[ref], method_references=[method["url"]])

    def paragraph(key, method):
        claim = dict(text=f"Rate for {key}.", basis="program_fact", **citation(key, method))
        return dict(kind="paragraph", claims=[claim])

    north, south = paragraph("north", methods[0]), paragraph("south", methods[1])
    paper = generate(report=dict(title="Rates", blocks=[north, south]))
    handout = generate(report=dict(title="Rates", blocks=[south]))
    for identity in (paper, handout):
        publish_report(client, tools, ctx, store, identity)
    client.put(
        root + "/primary", json=dict(report_id=paper, maintain=True, expected=None)
    ).raise_for_status()
    original, handout_copy = delivery(paper), delivery(handout)
    old = original[1]
    first, second = [b["claims"][0]["id"] for b in old["narrative"]["blocks"]]
    assert store.write(ctx.task_id, ctx.task_generation, "result", {}, status="succeeded")
    tools, ctx, store = writing_task(client, config, study, question="请核对两处样本范围。")
    east, west = citation("east", methods[2]), citation("west", methods[3])
    proposal = generate(
        report_id=paper,
        suggestion="Correct the two populations and their sampling references.",
        text_edits=[
            dict(claim_path=first, before="north", after="east"),
            dict(claim_path=second, before="south", after="west"),
        ],
        citation_edits=[dict(claim_path=first, **east), dict(claim_path=second, **west)],
    )
    new = materials(proposal)
    diff = client.get(f"{root}/{paper}/changes/{proposal}").raise_for_status().json()
    assert diff["partial"]
    changes = diff["changes"]
    assert [c["path"] for c in changes if c["citations_changed"]] == [first, second]
    ctx.results.clear()
    monkeypatch.setattr(method_references, "reference_by_url", lambda url: None)
    response = client.post(
        f"{root}/{paper}/decision", json=dict(report_id=proposal, decision=decision, paths=[first])
    )
    assert response.status_code == 200, response.text
    current = response.json()
    revised = delivery(current)
    delivered = revised[0]
    if decision == "accept":
        assert current != paper
        assert delivered["edition"]["previous_id"] == paper
        assert delivered["edition"]["changed_paths"] == [first]
        _check_readings(revised, new, old, methods)
        assert delivery(paper) == original
    else:
        assert current == paper
        assert delivered["html"] == original[0]["html"]
        assert revised[1:] == original[1:]

    remaining = delivered["suggestion"]
    assert remaining["paths"] == [second]
    pending = remaining["report_id"]
    review = client.get(f"{root}/{current}/changes/{pending}").raise_for_status().json()
    assert review["decision_required"] and review["changes"] == [changes[1]]
    assert client.get(f"{root}/{pending}/handover").status_code == 404
    assert {r["id"] for r in client.get(root).json()} == {paper, handout, current}
    assert delivery(handout) == handout_copy
    if decision == "decline":
        # Accepting the remainder must never resurrect the first, rejected reading.
        accepted = (
            client.post(f"{root}/{paper}/decision", json=dict(report_id=pending, decision="accept"))
            .raise_for_status()
            .json()
        )
        _check_readings(delivery(accepted), old, new, methods)
        assert delivery(paper) == original
    else:
        accepted = current

    # Replacing the maintenance request must not withdraw the earlier independent deliveries.
    turn = next(t for t in store.summaries(ctx.owner, ctx.research_id) if t.id == ctx.task_id)
    replace_message(
        store,
        ctx.owner,
        ctx.research_id,
        ReplaceUserMessage(**op(event_id=turn.editable_message.event_id, text="只核对资料。")),
    )
    assert {r["id"] for r in client.get(root).json()} == {paper, handout}
    assert client.get(f"{root}/{current}/changes/{pending}").status_code == 404
    assert client.get(f"{root}/{accepted}/handover").status_code == 404
    assert delivery(paper) == original
    assert delivery(handout) == handout_copy
