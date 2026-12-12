"""Saved file inputs and code execution validation, independent of live source assets."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from grammosaic.app.storage import PreparationRow, ResearchRecord
from grammosaic.assistant.tasks.context import model_research_state
from grammosaic.assistant.tasks.store import StartTask, TaskStore
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.native_schema import function_parameters, model_parameters
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.data.samples.analysis_wide import VERSION, key, wide_identity_payload
from grammosaic.data.samples.analysis_wide_reader import AnalysisWideReader
from grammosaic.data.samples.frozen_review import FrozenPreparationReader
from grammosaic.research import code
from grammosaic.research.code_inputs import (
    file_layout,
    file_preview,
    json_layout,
    read_examples,
    value_manifest,
)
from grammosaic.research.objects import WorkspacePlan
from tests.fixtures.assistant.frozen_reviews import frozen as frozen
from tests.fixtures.assistant.frozen_reviews import save_plan, specification
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op


def command(script="pass", **kwargs):
    return code.CodeCommand(
        operation_id=uuid4().hex, title="Synthetic inputs", language="python", code=script, **kwargs
    )


def test_source_table_layout_exposes_wrapper_and_native_node_fields_without_metadata():
    original = {
        "metadata": {"description": "full source metadata remains in the file"},
        "rows": [
            {
                "ordinal": 1,
                "source_id": "dial1234",
                "values": {"id": "dial1234", "level": "dialect", "parent_id": None},
            },
            {
                "ordinal": 2,
                "source_id": "lang1234",
                "values": {
                    "id": "lang1234",
                    "level": "language",
                    "parent_id": "fami1234",
                    "name": "Example",
                },
            },
        ],
    }
    layout = json_layout(original)
    rows = layout["collections"]["rows"]
    assert rows["count"] == 2
    assert rows["fields"] == {"ordinal": ["number"], "source_id": ["string"], "values": ["object"]}
    assert rows["values_fields"] == {
        "id": ["string"],
        "level": ["string"],
        "parent_id": ["null", "string"],
        "name": ["string"],
    }
    assert layout["fields"]["metadata"] == "object"
    assert "full source metadata" not in str(layout)
    assert original["rows"][0]["values"]["level"] == "dialect"


def test_material_layout_describes_observations_including_later_optional_fields():
    layout = json_layout(
        {
            "observations": [
                {"object_key": "language:a", "value": None, "raw_record": {"original": "?"}},
                {"object_key": "language:b", "value": 1, "selection_eligible": False},
            ]
        }
    )
    fields = layout["collections"]["observations"]["fields"]
    assert fields["value"] == ["null", "number"]
    assert fields["selection_eligible"] == ["boolean"]
    assert fields["raw_record"] == ["object"]
    assert "original" not in str(layout)


def test_table_layout_uses_headers_and_lossless_string_cell_semantics():
    assert file_layout(b'\xef\xbb\xbfID,label\n001,"a,b"\n', "csv") == {
        "type": "table",
        "columns": ["ID", "label"],
        "cell_type": "string",
    }
    assert file_layout(b"not-json", "json")["type"] == "unparsed"
    ambiguous = b'[{"value": 1, "value": 2}]'
    assert file_layout(ambiguous, "json")["type"] == "unparsed"
    assert file_preview(ambiguous, "json")["status"] == "unavailable"


def test_mount_preview_reads_real_json_rows_and_table_cells_by_format():
    preview = file_preview(
        b'{"metadata":{"source":"test"},"rows":[{"values":{"code":"001"}}]}', "json"
    )
    assert preview["structure"]["fields"] == ["metadata", "rows"]
    rows = preview["structure"]["collections"]["rows"]
    assert rows["count"] == 1
    assert rows["first_item"]["example_fields"]["values"]["example_fields"] == {"code": "001"}
    nested = file_preview(b'{"data":{"groups":[1,2]}}', "json")
    assert nested["structure"]["objects"]["data"]["example_fields"]["groups"]["count"] == 2
    csv_preview = file_preview(b'id,label\n001,"a,b"\n002,\n', "csv")
    assert csv_preview["first_rows"] == [{"0": "001", "1": "a,b"}, {"0": "002", "1": ""}]
    assert file_preview(b'id\n' + b'x' * 150_000, "csv")["rows_unavailable"]
    assert file_layout(b"x" * 150_000, "csv")["type"] == "unparsed"


@pytest.mark.parametrize("number", ["NaN", "-Infinity", "1e999"])
def test_nonfinite_inline_inputs_are_rejected_before_creating_a_run(clients, number):
    client, _, config = clients
    rid = create(client)["id"]
    owner = client.get("/api/auth/me").json()["id"]
    service = client.app.state.relationships.research
    endpoint = f"/api/researches/{rid}/code-runs"
    value = '{"nested": [' + number + "]}"
    request = command().model_dump_json(exclude={"inputs"})
    response = client.post(
        endpoint,
        content=request.removesuffix("}") + ',"inputs":' + value + "}",
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 400, response.text
    assert response.json()["code"] == "invalid_input"
    assert "finite numbers" in response.json()["detail"]

    tools = ResearchTools(service, config)
    result = tools.call(
        tools.begin(owner, rid),
        "code.execute",
        dict(
            title="Synthetic inputs",
            language="python",
            code="pass",
            inputs=[dict(name="value", value_json=value)],
        ),
    )
    assert result.status == "error" and result.error.code == "invalid_input", result
    assert "finite numbers" in result.error.message
    assert client.get(endpoint).json() == []


def test_owned_preparation_export_uses_complete_csv(frozen):
    f = frozen
    service = f.a.app.state.relationships.research
    request = command(
        files=[
            {
                "kind": "preparation",
                "name": "data.csv",
                "preparation_id": f.payload["id"],
                "query": {"variable_ids": [], "scope": None},
            }
        ]
    )
    result = code.execute(service, f.owner, f.research["id"], request)
    assert result.status == "succeeded", result.error
    actual = f.config.runtime_root / "code-runs" / result.id / "files" / "data.csv"
    assert actual.read_text() == f.reader.export_csv({"variable_ids": []}).replace("\r\n", "\n")
    assert result.resolved_files[0].rows == len(f.reader.table.rows)
    other = create(f.a)
    rejected = code.execute(service, f.owner, other["id"], command(files=request.files))
    assert rejected.status == "failed" and "NotFoundError" in rejected.error


def test_four_plan_references_mount_original_frozen_rows(frozen, monkeypatch):
    f = frozen
    service = f.a.app.state.relationships.research
    readers = {f.reader.header.id: f.reader}
    jobs = [f.payload]
    for number in range(2, 5):
        identity = f"original-preparation-{number}"
        header = f.reader.header.model_copy(deep=True)
        header.execution_input.execution_id = identity
        table = f.reader.table.model_copy(deep=True)
        languages = sorted({row["language_id"] for row in table.rows})[:-number]
        table.rows = [row for row in table.rows if row["language_id"] in languages]
        header.language_count = len(languages)
        digest = header.id = key(VERSION, wide_identity_payload(header), table.rows)
        reader = AnalysisWideReader(header, table, list(header.measurements.values()), f.catalog)
        binding = reader.binding()
        jobs.append(
            {
                **f.payload,
                "id": identity,
                "source_preparation_id": digest,
                "preparation_id": digest,
                "frozen_binding": binding.model_dump(mode="json"),
            }
        )
        readers[digest] = reader
    plans = [
        WorkspacePlan(
            id=f"workspace-plan-{index}", version=1, scope=None, preparation_job_id=job["id"]
        ).model_dump(mode="json")
        for index, job in enumerate(jobs)
    ]
    with service.database.session() as session:
        for job in jobs[1:]:
            session.add(
                PreparationRow(
                    id=job["id"],
                    owner_id=f.owner,
                    research_id=f.research["id"],
                    status="ready",
                    generation=1,
                    payload=job,
                    binding=f.paths,
                )
            )
        record = session.get(ResearchRecord, f.research["id"])
        record.payload = {**record.payload, "plans": plans}
        session.commit()
    monkeypatch.setattr(
        FrozenPreparationReader,
        "open",
        lambda *_, expected_preparation_id, **__: readers[expected_preparation_id],
    )

    tools = ResearchTools(service, f.config)
    try:
        ctx = tools.begin(f.owner, f.research["id"])
        references = []
        for index, job in enumerate(jobs):
            reader = readers[job["source_preparation_id"]]
            fixture_view = SimpleNamespace(
                **{**vars(f), "payload": job, "reader": reader, "source": reader.source}
            )
            plan = save_plan(
                fixture_view, specification(job["source_preparation_id"]), plan_id=f"plan-{index}"
            )
            result = tools.call(ctx, "workspace.plan.read", {"plan_id": plans[index]["id"]})
            assert result.status == "ok", result.error
            preparation = compact(result.model_dump())["data"]["value"]["preparation"]
            compiled = tools.call(ctx, "analysis.plan", {"plan_id": plan["id"]})
            assert compiled.status == "ok", compiled.error
            assert (
                compact(compiled.model_dump())["data"]["preparation"]["code_input"]
                == preparation["code_input"]
            )
            assert preparation["preparation_job_id"] == job["id"]
            assert preparation["content_digest"] == job["source_preparation_id"]
            references.append(preparation["code_input"])

        opening = model_research_state(service, f.owner, f.research["id"], ctx.research)
        assert [plan["preparation"]["code_input"] for plan in opening["plans"]] == references

        task = TaskStore(service, f.config).command(
            f.owner,
            f.research["id"],
            "start",
            StartTask(
                **op(expected_version=f.research["version"], question="Read the frozen tables")
            ),
        )
        job_context = tools.begin(f.owner, f.research["id"])
        job_context.task_id, job_context.task_generation = task["id"], task["generation"]
        for job, reference in zip(jobs, references, strict=True):
            read = tools.call(job_context, "analysis.job", {"job_id": job["id"]})
            assert read.status == "ok", read.error
            assert read.data["value"]["code_input"] == reference
            assert compact(read.model_dump())["data"]["value"]["code_input"] == reference

        parameters = function_parameters(model_parameters(tools.tools["code.execute"].input))
        preparation_schema = parameters["$defs"]["PreparationInput"]
        assert "preparation_job_id" in preparation_schema["properties"]
        assert "preparation_id" not in preparation_schema["properties"]
        assert all(
            set(reference) == set(preparation_schema["required"]) for reference in references
        )

        result = tools.call(
            ctx,
            "code.execute",
            dict(
                title="Read four original preparations",
                language="python",
                code="pass",
                files=references,
            ),
        )
        assert result.status == "ok", result.error
        run = result.data["value"]
        assert run["status"] == "succeeded", run["error"]
        assert len({reference["name"] for reference in references}) == len(references)
        files = f.config.runtime_root / "code-runs" / run["id"] / "files"
        for job, reference, file in zip(jobs, references, run["resolved_files"], strict=True):
            reader = readers[job["source_preparation_id"]]
            assert file["provenance"]["preparation_job_id"] == job["id"]
            assert file["provenance"]["content_digest"] == job["source_preparation_id"]
            assert file["rows"] == len(reader.table.rows)
            assert (files / reference["name"]).read_text() == reader.export_csv().replace(
                "\r\n", "\n"
            )

        mistaken_ref = {**references[0], "preparation_job_id": references[0]["content_digest"]}
        rejected = code.execute(service, f.owner, f.research["id"], command(files=[mistaken_ref]))
        assert rejected.status == "failed"
        assert mistaken_ref["name"] in rejected.error
        assert "no owned preparation job found" in rejected.error

        bad_query = {**references[0], "query": {"scope": {"family_roots": ["unknown"]}}}
        rejected = code.execute(service, f.owner, f.research["id"], command(files=[bad_query]))
        assert rejected.status == "failed"
        assert "frozen_query (invalid_frozen_query)" in rejected.error
    finally:
        tools.close()


@pytest.mark.parametrize("name", ["../x", "/tmp/x", ".", "x/y", ""])
def test_input_paths_rejected(name):
    with pytest.raises(ValidationError):
        command(files=[{"kind": "artifact", "name": name, "run_id": "r", "artifact_name": "a"}])


def test_duplicate_names_rejected():
    with pytest.raises(ValidationError):
        command(files=[{"kind": "artifact", "name": "a", "run_id": "r", "artifact_name": "a"}] * 2)


@pytest.mark.parametrize("language", ["python", "r"])
def test_value_manifest_reads_original_named_object_without_globals(clients, language):
    a, _, _ = clients
    rid = create(a)["id"]
    owner = a.get("/api/auth/me").json()["id"]
    service = a.app.state.relationships.research
    name = 'posterior "summary"\\原值'
    original = {"probabilities": [{"mean": 0.314159}], "missing": None}
    manifest = value_manifest({name: original})
    script = manifest[0].read_examples[language]
    script += (
        "\nassert value['probabilities'][0]['mean'] == 0.314159\n"
        "assert value['missing'] is None\nassert 'INPUTS' not in globals()"
        if language == "python"
        else "\nstopifnot(value$probabilities[[1]]$mean == 0.314159, is.null(value$missing))"
    )
    request = command(script, inputs={name: original}).model_copy(update={"language": language})
    result = code.execute(service, owner, rid, request)
    assert result.status == "succeeded", (result.error, result.stderr)
    assert result.input_manifest == manifest
    assert code.read_run(service, owner, rid, result.id).input_manifest == manifest


@pytest.mark.parametrize("language", ["python", "r"])
def test_upload_reader_examples_preserve_original_identifiers_and_codes(clients, language):
    client, _, _ = clients
    rid = create(client)["id"]
    owner = client.get("/api/auth/me").json()["id"]
    data = "id\tscore\n001\tNA\n002\t0\n".encode("utf-16")
    response = client.post(
        f"/api/researches/{rid}/files",
        params={"filename": "original.tsv", "purpose": "data", "operation_id": uuid4().hex},
        headers={"Content-Type": "application/octet-stream"},
        content=data,
    )
    response.raise_for_status()
    file_id = response.json()["id"]
    body = client.get(f"/api/researches/{rid}/files/{file_id}/content").json()
    assert body["rows"] == [["001", "NA"], ["002", "0"]]
    example = read_examples("/work/files/table", "tsv", upload=data)[language]
    assertion = (
        "assert [(r['id'], r['score']) for r in value] == [('001','NA'), ('002','0')]"
        if language == "python"
        else "stopifnot(identical(value$id, c('001','002')), identical(value$score, c('NA','0')))"
    )
    request = command(
        example + "\n" + assertion,
        files=[{"kind": "upload", "name": "table", "file_id": file_id}],
    ).model_copy(update={"language": language})
    result = code.execute(client.app.state.relationships.research, owner, rid, request)
    assert result.status == "succeeded", (result.error, result.stderr)
    mounted, = result.resolved_files
    assert mounted.read_examples[language] == example
    assert mounted.layout["columns"] == ["id", "score"]
    assert mounted.preview["first_rows"] == [{"0": "001", "1": "NA"}, {"0": "002", "1": "0"}]


@pytest.mark.parametrize("language", ["python", "r"])
def test_manifest_uses_actual_format_for_extensionless_artifact(clients, language):
    a, _, config = clients
    rid = create(a)["id"]
    owner = a.get("/api/auth/me").json()["id"]
    service = a.app.state.relationships.research
    original = code.execute(
        service,
        owner,
        rid,
        command(
            "from pathlib import Path\nPath('outputs/table.csv').write_text('value\\n3\\n5\\n')"
        ),
    )
    script = read_examples("/work/files/table", "csv")[language]
    script += (
        "\nassert sum(int(row['value']) for row in value) == 8"
        if language == "python"
        else "\nstopifnot(sum(value$value) == 8)"
    )
    request = command(
        script,
        files=[
            {
                "kind": "artifact",
                "name": "table",
                "run_id": original.id,
                "artifact_name": "table.csv",
            }
        ],
    ).model_copy(update={"language": language})
    result = code.execute(service, owner, rid, request)
    assert result.status == "succeeded", (result.error, result.stderr)
    file = result.resolved_files[0]
    assert file.path == "/work/files/table" and file.format == "csv"
    assert file.layout == {"type": "table", "columns": ["value"], "cell_type": "string"}
    assert file.read_examples[language] in script
    tools = ResearchTools(service, config)
    ctx = tools.begin(owner, rid)
    preview = tools.call(ctx, "code.read", {"run_id": result.id, "input_file": "table"})
    value = preview.data["value"]
    assert value["preview"]["first_rows"] == [{"0": "3"}, {"0": "5"}]
    assert value["mount_again"] == {"kind": "run_input", "name": "table", "run_id": result.id}


def test_artifact_reuse_and_cross_research_rejection(clients):
    a, b, config = clients
    rid = create(a)["id"]
    owner = a.get("/api/auth/me").json()["id"]
    service = a.app.state.relationships.research
    original = code.execute(
        service,
        owner,
        rid,
        command(
            "from pathlib import Path; Path('outputs/data.bin').write_bytes(bytes(range(256)))"
        ),
    )
    request = command(
        "from pathlib import Path; assert Path('files/input.json').read_bytes()==bytes(range(256))",
        files=[
            {
                "kind": "artifact",
                "name": "input.json",
                "run_id": original.id,
                "artifact_name": "data.bin",
            }
        ],
    )
    result = code.execute(service, owner, rid, request)
    assert result.status == "succeeded", (result.error, result.stderr)
    assert result.resolved_files[0].sha256 == original.artifacts[0].sha256
    assert code.execute(service, owner, rid, request).id == result.id
    frozen = {"kind": "run_input", "run_id": result.id, "name": "input.json"}
    repeated = code.execute(service, owner, rid, command(request.code, files=[frozen]))
    assert repeated.status == "succeeded", repeated.error
    assert repeated.resolved_files == result.resolved_files
    other = create(a)["id"]
    rejected = code.execute(service, owner, other, command(files=request.files))
    assert rejected.status == "failed" and "NotFoundError" in rejected.error
    rejected = code.execute(service, owner, other, command(files=[frozen]))
    assert rejected.status == "failed" and "NotFoundError" in rejected.error
    path = config.runtime_root / "code-runs" / original.id / "work" / "outputs" / "data.bin"
    path.unlink()
    path.symlink_to("/usr/bin/python3")
    rejected = code.execute(service, owner, rid, command(files=request.files))
    assert rejected.status == "failed" and "Symbolic links" in rejected.error
