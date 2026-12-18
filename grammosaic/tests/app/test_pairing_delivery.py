"""Exercise the actual sandbox, persisted directory and cross-run file handoff."""

from grammosaic.research.code import pairing_directory
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op


def test_external_pairing_is_persisted_as_values_and_pending_choices(clients):
    client, _, config = clients
    research = create(client)["id"]
    service = client.app.state.assistant.store.service
    endpoint = f"/api/researches/{research}/code-runs"
    source = client.post(
        endpoint,
        json=op(
            title="Adopted coverage",
            language="python",
            code="""import csv
from grammosaic.data.samples.pairing import pairing_row
values = {"a": 0, "b": 3, "c": None}
rows = [pairing_row(s, ks, t, basis, values) for s, ks, t, basis in [
 ("one", ["a"], "a", "direct",), ("two", ["b"], None, "alias"),
 ("three", [], None, ""), ("four", ["c"], "c", "direct")]]
with open("outputs/sample.pairing.csv", "w") as f:
 w=csv.DictWriter(f,fieldnames=rows[0]); w.writeheader(); w.writerows(rows)
""",
        ),
    ).json()
    assert source["status"] == "succeeded", source
    (sample,) = pairing_directory(service, "user_a", research)
    assert sample["counts"] == dict(usable=1, pending=1, unmatched=1, missing_value=1)
    target = client.post(
        endpoint,
        json=op(
            title="Reuse original sample",
            language="python",
            files=[
                dict(
                    kind="artifact",
                    name="sample",
                    run_id=sample["run_id"],
                    artifact_name=sample["artifact_name"],
                )
            ],
            code="""import csv,json
rows=list(csv.DictReader(open(json.load(open('files.json'))[0]['path'])))
print([(r['source_id'],r['value']) for r in rows if r['pairing_status']=='usable'])
print(next(r['candidate_values'] for r in rows if r['pairing_status']=='pending'))""",
        ),
    ).json()
    assert target["status"] == "succeeded", target
    assert target["stdout"].splitlines() == ["[('one', '0')]", '{"b": 3}']
    from grammosaic.research.code import ReplaceArtifact, replace_artifact

    # The replacement identifies downstream readers without modifying their input.
    revised = client.post(
        endpoint,
        json=op(
            title="Revised choice",
            language="python",
            code=source["code"].replace(
                '"two", ["b"], None, "alias"', '"two", ["b"], "b", "expert decision"'
            ),
        ),
    ).json()
    receipt = replace_artifact(
        service,
        "user_a",
        research,
        ReplaceArtifact(
            **op(
                original={"run_id": source["id"], "name": sample["artifact_name"]},
                replacement={
                    "run_id": revised["id"],
                    "name": sample["artifact_name"],
                    "reason": "Expert decision",
                },
            )
        ),
    )
    assert [r["run_id"] for r in receipt["prior_table_readers"]] == [target["id"]]
    (current,) = pairing_directory(service, "user_a", research)
    assert current["counts"]["usable"] == 2
    from grammosaic.assistant.tools.dispatcher import ResearchTools
    from grammosaic.assistant.workflows.segment_supply import retained_navigation

    tools = ResearchTools(service, config)
    try:
        ctx = tools.begin("user_a", research)
        receipt = tools.call(ctx, "code.list", {"view": "pairings"})
        assert receipt.status == "ok"
        assert receipt.data["items"] == [current]
        assert retained_navigation(receipt.model_dump(mode="json")) is None
    finally:
        tools.close()
