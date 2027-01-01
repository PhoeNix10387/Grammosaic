"""A file handed over alongside a report is a lead, not part of the article."""

import pytest

from grammosaic.storage.workspace import TaskRow
from tests.fixtures.assistant.report_author import draft, publish_report, writing_task
from tests.fixtures.assistant.tools import call
from tests.fixtures.saved_chart import add_csv
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def _publish(client, tools, ctx, store, *, table_run=None, title="Evidence brief"):
    document = draft(call(tools, ctx, "workspace.read").result_ref)
    document["title"] = title
    if table_run:
        document["blocks"].append({"kind": "artifact", "run_id": table_run, "name": "article.csv"})
    report = call(tools, ctx, "workspace.report.generate", report=document)
    identity = report.data["value"]["report_id"]
    publish_report(client, tools, ctx, store, identity)
    return identity


def _file(run_id, name, **selection):
    location = dict(kind="code", id=run_id, artifact_name=name, **selection)
    return {"kind": "evidence", "id": run_id, "location": location}


def _read(tools, ctx, report, reading, **options):
    return call(
        tools, ctx, "workspace.report.read", report_id=report, reading=reading, **options
    ).data["value"]


def test_publication_and_manual_edit_reopen_the_original_reply_and_only_its_extra_files(
    clients, saved_csv,
):
    client, _, config = clients
    tools, ctx, store = writing_task(client, config, create(client))
    result = call(
        tools, ctx, "code.execute", title="Sample coverage", language="python",
        code=r"""
for name in ("article", "appendix", "members", "rates", "selected", "uncited", "fragment", "other"):
    open(f"outputs/{name}.csv", "w").write(f"sample,n\n{name},17\n")
open("outputs/summary.json", "w").write('{"n":17}')
""",
    ).data["value"]
    assert result["status"] == "succeeded", result
    run = result["id"]

    def address(group, name):
        position = [item["name"] for item in result[group]].index(name)
        return f"E10#/data/value/{group}/{position}"

    members = address("artifacts", "members.csv")
    rates = address("saved_tables", "rates.csv")
    report = _publish(client, tools, ctx, store, table_run=run)
    reply = {
        "text": (
            "[报告](E7) 和 [附表](E2)（[同一份](E3)）。见 [文内表](E1)、[一行](E4)、"
            "[估计](E5)、[别处的表](E6)、[片段](E9#/data/value/rows/0)。示例 `[表](E8)`。"
            f"另附 [清单]({members})、[比例表]({rates})。"
        ),
        "inline_links": {
            "E7": {"kind": "report", "id": report},
            "E2": _file(run, "appendix.csv"),
            "E3": {"kind": "code", "id": run, "artifact_name": "appendix.csv"},
            "E1": _file(run, "article.csv"),
            "E4": _file(run, "selected.csv", row_indices=[0]),
            "E5": _file(run, "summary.json", pointer="/n"),
            "E6": _file(saved_csv[4].id, "data.csv"),
            "E8": _file(run, "uncited.csv"),
            "E9#/data/value/rows/0": _file(run, "fragment.csv"),
            members: _file(run, "members.csv"),
            rates: _file(run, "rates.csv"),
        },
    }
    assert store.write(ctx.task_id, ctx.task_generation, "result", reply, status="succeeded")
    manual = client.post(
        f"/api/researches/{ctx.research_id}/reports/{report}/text",
        json=op(path="title", field="title", before="Evidence brief", after="Coverage"),
    )
    manual.raise_for_status()
    tools, ctx, _ = writing_task(client, config, tools.service.get(ctx.owner, ctx.research_id))
    for edition in (report, manual.json()):
        assert "earlier_reply_files" not in _read(tools, ctx, edition, "body")
        for reading in ("revision", "draft", "audit"):
            view = _read(tools, ctx, edition, reading)
            if reading == "draft":
                assert view["narrative"] and "html" not in view
                assert {"records", "results", "closure_record_id"}.isdisjoint(view)
            lead = view["earlier_reply_files"]
            assert (lead["report_id"], lead["edition_number"]) == (report, 1)
            history = lead["reply_read"]
            assert history["tool"] == "research.history"
            source = call(tools, ctx, history["tool"], **history["arguments"]).data["value"]
            event, = source["items"]
            assert event["text"] == reply["text"]
            reads = [item["read"] for item in lead["files"]]
            assert sorted(r["arguments"]["name"] for r in reads) == [
                "appendix.csv", "members.csv", "rates.csv",
            ]
    for reader in reads:
        assert reader["tool"] == "code.artifact" and reader["arguments"]["run_id"] == run
        original = call(tools, ctx, reader["tool"], **reader["arguments"])
        label = reader["arguments"]["name"].removesuffix(".csv")
        assert original.data["value"]["content"] == f"sample,n\n{label},17\n"
    assert "earlier_reply_files" not in _read(tools, ctx, report, "audit", offset=1)


def test_download_url_without_an_alias_resolves_only_a_whole_file_in_the_same_study(clients):
    client, _, config = clients
    tools, ctx, store = writing_task(client, config, create(client))

    def tables(context):
        run = call(
            tools, context, "code.execute", title="Sample sizes", language="python",
            code=r"""
open("outputs/样本 附表.csv", "w").write("n\n23\n")
open("outputs/rows.csv", "w").write("n\n6\n17\n")
""",
        ).data["value"]
        assert run["status"] == "succeeded", run
        return run["id"], {item["name"]: item["url"] for item in run["artifacts"]}

    run, urls = tables(ctx)
    _, other = tables(tools.begin(ctx.owner, create(client)["id"]))
    report = _publish(client, tools, ctx, store)
    url = urls["样本 附表.csv"]
    assert client.get(url).content == b"n\n23\n"
    reply = {
        "text": (
            f"[报告](E1) 和 [附表]({url}#download)。"
            f"[选区]({urls['rows.csv']}#row=1)、[另一项目]({other['rows.csv']}#download)。"
        ),
        "inline_links": {"E1": {"kind": "report", "id": report}},
    }
    assert store.write(ctx.task_id, ctx.task_generation, "result", reply, status="succeeded")
    tools, ctx, _ = writing_task(client, config, tools.service.get(ctx.owner, ctx.research_id))
    for reading in ("revision", "draft", "audit"):
        lead = _read(tools, ctx, report, reading)["earlier_reply_files"]
        file, = lead["files"]
        assert file["read"] == {
            "tool": "code.artifact", "arguments": {"run_id": run, "name": "样本 附表.csv"},
        }
    original = call(tools, ctx, file["read"]["tool"], **file["read"]["arguments"])
    assert original.data["value"]["content"] == "n\n23\n"


@pytest.mark.parametrize("suggestion", [True, False])
def test_only_new_formal_handover_replaces_the_original_reply(clients, saved_csv, suggestion):
    client, service, owner, study, run, _ = saved_csv
    add_csv(service, run, "extra.csv", b"n\n19\n")
    tools, ctx, store = writing_task(client, clients[2], service.get(owner, study))

    def deliver(ctx, report, name):
        links = {"E1": {"kind": "report", "id": report}, "E2": _file(run.id, name)}
        assert store.write(ctx.task_id, ctx.task_generation, "result", {
            "text": "[报告](E1) 和 [附表](E2)", "inline_links": links,
        }, status="succeeded")

    first = _publish(client, tools, ctx, store)
    author = ctx.task_id
    deliver(ctx, first, "data.csv")
    root = f"/api/researches/{study}/reports"
    if suggestion:
        client.put(root + "/primary", json={
            "report_id": first, "expected": None, "maintain": True,
        }).raise_for_status()
    tools, ctx, store = writing_task(client, clients[2], service.get(owner, study))
    edited = call(
        tools, ctx, "workspace.report.generate", report_id=first,
        text_edits=[dict(claim_path="title", before="Evidence brief", after="Revised")],
        **({"suggestion": "Make the study scope clear."} if suggestion else {}),
    )
    second = edited.data["value"]["report_id"]
    if suggestion:
        assert edited.data["value"]["awaiting_researcher"]
        deliver(ctx, first, "extra.csv")
        response = client.post(
            f"{root}/{first}/decision", json={"report_id": second, "decision": "accept"}
        )
        assert response.json() == second
        assert client.get(f"{root}/{second}").json()["edition"]["editor"] == "assistant"
    else:
        publish_report(client, tools, ctx, store, second)
        deliver(ctx, second, "extra.csv")
    tools, ctx, _ = writing_task(client, clients[2], service.get(owner, study))
    for edition in (first, second):
        lead = _read(tools, ctx, edition, "revision")["earlier_reply_files"]
        original = suggestion or edition == first
        assert lead["report_id"] == (first if original else second)
        if original:
            assert lead["reply_read"]["arguments"]["task_id"] == author
        file, = lead["files"]
        assert file["read"]["arguments"]["name"] == ("data.csv" if original else "extra.csv")


@pytest.mark.parametrize("case", ["no_report", "two_reports", "withdrawn", "before_reply"])
def test_file_requires_one_unambiguous_visible_delivery(clients, saved_csv, case):
    client, service, owner, study, run, _ = saved_csv
    config = clients[2]
    tools, ctx, store = writing_task(client, config, service.get(owner, study))
    report = _publish(client, tools, ctx, store)
    links = {"E1": {"kind": "report", "id": report}, "E2": _file(run.id, "data.csv")}
    text = "[附表](E2)" if case == "no_report" else "[报告](E1) 和 [附表](E2)"
    if case == "two_reports":
        second = _publish(client, tools, ctx, store, title="Handout")
        links["E3"] = {"kind": "report", "id": second}
        text += "、[讲义](E3)"
    assert store.write(
        ctx.task_id, ctx.task_generation, "result", {"text": text, "inline_links": links},
        status="succeeded",
    )
    tools, reader, _ = writing_task(client, config, service.get(owner, study))
    if case in {"withdrawn", "before_reply"}:
        with service.database.session() as session:
            author = session.get(TaskRow, ctx.task_id)
            if case == "withdrawn":
                author.payload = {**author.payload, "withdrawn_from_generation": author.generation}
            else:
                task = session.get(TaskRow, reader.task_id)
                boundary = {"through_event": author.payload["user_message_event_id"]}
                task.payload = {**task.payload, "session_context": boundary}
            session.commit()
    for reading in ("revision", "draft", "audit"):
        assert "earlier_reply_files" not in _read(tools, reader, report, reading)
