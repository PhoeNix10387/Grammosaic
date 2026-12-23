"""Saved file inputs and code execution validation, independent of live source assets."""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.research import code
from grammosaic.research.code_inputs import (
    file_layout,
    file_preview,
    json_layout,
    read_examples,
    value_manifest,
)
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create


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
    service = client.app.state.research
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
    service = a.app.state.research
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
    result = code.execute(client.app.state.research, owner, rid, request)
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
    service = a.app.state.research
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
    assert value["mount_again"] == {
        "kind": "run_input", "name": "table", "input_name": "table", "run_id": result.id,
    }


def test_same_input_name_from_two_runs_preserves_each_origin(clients):
    a, _, _ = clients
    rid = create(a)["id"]
    owner = a.get("/api/auth/me").json()["id"]
    service = a.app.state.research

    def do(script="pass", files=()):
        return code.execute(service, owner, rid, command(script, files=files))

    source = do(
        "from pathlib import Path\n"
        "for i in (1, 2): Path(f'outputs/{i}.csv').write_text(f'x\\n{i}\\n')"
    )
    assert source.status == "succeeded", source.error
    old = [
        do(files=[{"kind": "artifact", "name": "folds", "run_id": source.id,
                   "artifact_name": f"{i}.csv"}])
        for i in (1, 2)
    ]
    mounts = [
        {**code.read_bound_input(service, r, "folds")["mount_again"], "name": alias}
        for r, alias in zip(old, ("prior", "updated"), strict=True)
    ]
    result = do(
        "import csv\n"
        "assert [list(csv.DictReader(open('files/' + k)))[0]['x'] "
        "for k in ('prior', 'updated')] == ['1', '2']",
        files=mounts,
    )
    assert result.status == "succeeded", (result.error, result.stderr)
    for r, binding, f in zip(old, mounts, result.resolved_files, strict=True):
        original, = r.resolved_files
        assert original.name == "folds" and f.name == binding["name"]
        assert original.sha256 == f.sha256 and original.provenance == f.provenance
        assert f.path == "/work/files/" + f.name
        assert all(f.path in f.read_examples[key] for key in ("python", "r"))
        assert code.read_bound_input(service, result, f.name)["preview"] == original.preview
    wrong = do(files=[{**mounts[0], "input_name": "unknown"}])
    assert wrong.status == "failed" and "folds" in wrong.error and "unknown" in wrong.error
    with pytest.raises(ValidationError):
        command(files=[{**mounts[0], "input_name": "../folds"}])


def test_artifact_reuse_and_cross_research_rejection(clients):
    a, b, config = clients
    rid = create(a)["id"]
    owner = a.get("/api/auth/me").json()["id"]
    service = a.app.state.research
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
    path = (
        config.runtime_root
        / "code-runs"
        / original.research_id
        / original.id
        / "work"
        / "outputs"
        / "data.bin"
    )
    path.unlink()
    path.symlink_to("/usr/bin/python3")
    rejected = code.execute(service, owner, rid, command(files=request.files))
    assert rejected.status == "failed" and "Symbolic links" in rejected.error
