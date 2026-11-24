"""Code files reach native tools, the same display reference and the saved report."""

# ruff: noqa: F401,F811
import base64
import json
from html.parser import HTMLParser

from grammosaic.app import reports
from grammosaic.app.report_narrative import ReportDraft
from grammosaic.app.research.discussion_contracts import CodeReference
from grammosaic.app.research.discussions import freeze_reference
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
from tests.fixtures.workspace import clients, create, op


def test_file_input_tool_display_discussion_and_report_use_the_same_product(clients):
    a, _, config = clients
    research = create(a)
    root = f"/api/researches/{research['id']}"
    source = a.post(
        root + "/code-runs",
        json=op(
            title="Synthetic observations",
            language="python",
            code="from pathlib import Path\n"
            "Path('outputs/values.csv').write_text('value\\n' + '2\\n' * 700)",
        ),
    ).json()
    assert source["status"] == "succeeded", source
    service = a.app.state.relationships.research
    owner = a.get("/api/auth/me").json()["id"]
    tools = ResearchTools(service, config)
    ctx = tools.begin(owner, research["id"])
    native, _, _ = ResearchAgent(
        tools, ctx, TaskRequirements(allowed_tools=["code.execute"])
    ).native_surface()
    execute = next(tool for tool in native if tool["name"] == "code__execute")
    assert "files" in execute["parameters"]["required"]
    assert all(
        kind in json.dumps(execute)
        for kind in ("materials", "matching", "context", "sample", "preparation", "artifact")
    )

    # This task has never read the original CSV into its evidence/context.
    result = tools.call(
        ctx,
        "code.execute",
        {
            "title": "Synthetic file summary",
            "language": "python",
            "files": [
                {
                    "kind": "artifact",
                    "name": "observations",
                    "run_id": source["id"],
                    "artifact_name": "values.csv",
                }
            ],
            "code": """import csv, json
from pathlib import Path
file = json.loads(Path('files.json').read_text())[0]
values = [float(row['value']) for row in csv.DictReader(Path(file['path']).open())]
Path('outputs/summary.csv').write_text('count,total\\n' + str(len(values)) + ',' + str(sum(values)))
print(len(values))
""",
        },
    )
    assert result.status == "ok", result
    run = result.data["value"]
    assert run["status"] == "succeeded" and run["stdout"] == "700\n", run
    assert "inputs" not in run and "code" not in run
    assert run["resolved_files"][0]["sha256"] == source["artifacts"][0]["sha256"]
    assert "2\n2\n2\n" not in json.dumps(result.model_dump(), ensure_ascii=False)
    assert a.get(run["artifacts"][0]["url"]).text == "count,total\n700,1400.0"

    reading = {
        "run_id": run["id"],
        "artifact_name": "summary.csv",
        "row_indices": None,
        "selection_ids": None,
    }
    saved = a.put(
        root + "/view",
        json=op(
            expected_version=research["view_version"],
            view={
                **research["view"],
                "center": "analysis",
                "results_view": "code",
                "code_reading": reading,
            },
        ),
    )
    assert saved.status_code == 200, saved.text
    state = a.get(root).json()
    assert state["view"]["code_reading"] == reading
    position = {"kind": "code", **reading, "scroll": 0}
    continued = a.put(
        root + "/continuity",
        json=op(
            expected_view_version=state["view_version"],
            continuity={"reading": position, "return_to": position},
        ),
    )
    assert continued.status_code == 200, continued.text
    reference = freeze_reference(service, owner, research["id"], CodeReference(**reading))
    assert reference["value"]["resolved_files"] == run["resolved_files"]
    assert reference["request"]["artifact_name"] == "summary.csv"

    content = tools.call(ctx, "code.artifact", {"run_id": run["id"], "name": "summary.csv"})
    claim = dict(
        text="The teaching records total 1400.",
        basis="inference",
        qualification="Synthetic data flow only.",
        evidence_refs=[content.result_ref],
    )
    report = reports.generate_report(
        service,
        a.app.state.relationships,
        owner,
        research["id"],
        narrative=ReportDraft.model_validate(
            {
                "title": "Original file report",
                "answer": claim,
                "findings": [
                    {
                        "title": "Total",
                        "claim": claim,
                        "artifacts": [
                            {"run_id": run["id"], "name": "summary.csv", "caption": "Actual table"}
                        ],
                    }
                ],
            }
        ),
    )
    assert (
        report.materials.code_artifacts[0]["execution"]["resolved_files"] == run["resolved_files"]
    )

    class Attachments(HTMLParser):
        files = {}

        def handle_starttag(self, tag, attrs):
            attributes = dict(attrs)
            if tag == "a" and attributes.get("download"):
                self.files[attributes["download"]] = base64.b64decode(
                    attributes["href"].split(",", 1)[1]
                )

    attachments = Attachments()
    attachments.feed(report.html)
    assert attachments.files["summary.csv"] == b"count,total\n700,1400.0"
    assert "Actual table" in report.html
    assert "700,1400.0" not in report.html

    # Navigation does not grant access to a different study, even for its owner.
    other = create(a)
    bad = a.put(
        f"/api/researches/{other['id']}/view",
        json=op(
            expected_version=other["view_version"],
            view={
                **other["view"],
                "center": "analysis",
                "results_view": "code",
                "code_reading": reading,
            },
        ),
    )
    assert bad.status_code == 404
    assert (
        a.put(
            f"/api/researches/{other['id']}/continuity",
            json=op(
                expected_view_version=other["view_version"],
                continuity={"reading": position},
            ),
        ).status_code
        == 404
    )
    state = a.get(root).json()
    assert (
        a.put(
            root + "/view",
            json=op(
                expected_version=state["view_version"],
                view={**state["view"], "code_reading": {**reading, "artifact_name": "absent.csv"}},
            ),
        ).status_code
        == 404
    )
