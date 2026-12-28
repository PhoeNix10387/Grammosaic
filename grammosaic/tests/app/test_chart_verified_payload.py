"""A restore between verification and parsing must not change the saved reading."""

import base64
from hashlib import sha256
from types import SimpleNamespace

import pytest

from grammosaic.app.code_reports import collect_artifacts
from grammosaic.errors import ConflictError
from grammosaic.research import code
from grammosaic.research.code_views import (
    ViewSource,
    attach_views,
    read_visual_selection,
    save_chart,
)
from tests.fixtures.saved_chart import add_csv, command
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients


def _restore_after_check(monkeypatch, run_id, name, original, replacement):
    verify = code._verified_product
    checks = []

    def restore(service, owner, research_id, run, filename):
        path, artifact, data = verify(service, owner, research_id, run, filename)
        checks.append((run, filename))
        if (run, filename) == (run_id, name):
            assert original in data
            backup = path.with_suffix(".restore")
            backup.write_bytes(data.replace(original, replacement))
            backup.replace(path)
        return path, artifact, data

    monkeypatch.setattr(code, "_verified_product", restore)
    return checks


@pytest.mark.parametrize("target", ["attachment", "declaration", "plot"])
def test_report_keeps_verified_bytes_and_shares_repeated_references(saved_csv, monkeypatch, target):
    _, service, owner, research, run, raw = saved_csv
    scope = service, owner, research, run.id
    request = command()
    if target == "plot":
        request.selections = []  # All marks come from the CSV.
    chart = save_chart(*scope, request)
    attachment = run.artifacts[0]
    name = chart.name if target == "declaration" else attachment.name
    change = (b"New chart", b"Different") if target == "declaration" else (b"B,2", b"B,7")
    checks = _restore_after_check(monkeypatch, run.id, name, *change)
    ref = SimpleNamespace(
        run_id=run.id, name=attachment.name if target == "attachment" else chart.name
    )
    draft = SimpleNamespace(findings=[SimpleNamespace(artifacts=[ref, ref], visualizations=[])])
    (item,) = collect_artifacts(service, owner, research, draft)
    if target == "attachment":
        assert base64.b64decode(item["content_base64"]) == raw
        assert item["sha256"] == attachment.sha256
    else:
        assert item["source_sha256"] == chart.sha256
        assert item["view_manifest"]["title"] == "New chart"
        assert item["chart_data"]["rows"] == [["B", "2", "g1"], ["A", "3", "g2"]]
        assert item["chart_data"]["sha256"] == attachment.sha256
        assert checks.count((run.id, chart.name)) == 1
    assert checks.count((run.id, attachment.name)) == 1
    with pytest.raises(ConflictError, match="Saved code artifact changed"):
        collect_artifacts(service, owner, research, draft)


def test_report_uses_external_plot_and_local_comparison_with_the_same_filename(
    saved_csv, monkeypatch
):
    _, service, owner, research, run, _ = saved_csv
    other = run.model_copy(update={"id": "other", "operation_id": "other", "artifacts": []})
    add_csv(service, other, "data.csv", b"category,value,group\nB,66.67,g1\nA,25,g2\n")
    local = dict(run_id=run.id, artifact_name="data.csv", column="value")
    request = command(
        key_comparisons=[
            dict(
                kind="proportion",
                outcome="B",
                scope="fixture",
                focal=dict(
                    label="g1",
                    numerator=[dict(local, row_index=0)],
                    denominator=[dict(local, row_index=1)],
                ),
            )
        ]
    )
    request.chart.source.run_id = other.id
    request.selections[0].sources[0].run_id = other.id
    chart = save_chart(service, owner, research, run.id, request)
    checks = _restore_after_check(monkeypatch, run.id, "data.csv", b"B,2", b"B,1")
    ref = SimpleNamespace(run_id=run.id, name=chart.name)
    draft = SimpleNamespace(findings=[SimpleNamespace(artifacts=[ref], visualizations=[])])
    (item,) = collect_artifacts(service, owner, research, draft)
    assert item["chart_data"]["run_id"] == other.id
    assert item["chart_source_sha256"] == other.artifacts[0].sha256
    assert item["chart_data"]["rows"][0] == ["B", "66.67", "g1"]
    assert item["chart_comparisons"][0]["focal"]["numerator_count"] == 2
    assert checks.count((run.id, "data.csv")) == checks.count((other.id, "data.csv")) == 1


@pytest.mark.parametrize("target", ["declaration", "plot", "members", "explicit"])
def test_selection_keeps_verified_same_named_tables_from_separate_runs(
    saved_csv, monkeypatch, target
):
    _, service, owner, research, run, _ = saved_csv
    scope = service, owner, research, run.id
    other = run.model_copy(update={"id": "other", "operation_id": "other", "artifacts": []})
    add_csv(service, other, "data.csv", b'\xef\xbb\xbfglottocode,note\r\nabcd1234,"a\r\nb"\r\n')
    request = command()
    request.selections[0].sources.append(
        ViewSource(run_id=other.id, artifact_name="data.csv", row_indices=[0], sample_members=True)
    )
    chart = save_chart(*scope, request)
    changes = {
        "declaration": (run.id, chart.name, b"New chart", b"Different"),
        "plot": (run.id, "data.csv", b"A,3", b"A,7"),
        "members": (other.id, "data.csv", b"abcd", b"wxyz"),
        "explicit": (run.id, "data.csv", b"B,2", b"B,7"),
    }
    checks = _restore_after_check(monkeypatch, *changes[target])
    # Opening a generated mark resolves its plot, while the authored mark also
    # includes records from the other run.
    ids = ["row-0"] if target == "explicit" else ["row-0", "row:1"]
    result = read_visual_selection(*scope, chart.name, ids)
    assert result.title == "New chart"
    assert result.source_sha256 == run.artifacts[0].sha256
    member = result.items[0].sources[1]
    assert member.selection.rows == [["abcd1234", "a\r\nb"]]
    assert member.sha256 == other.artifacts[0].sha256
    assert member.glottocode_column == "glottocode"
    assert result.items[0].sources[0].selection.rows == [["B", "2", "g1"]]
    if target != "explicit":
        assert result.items[1].sources[0].selection.rows == [["A", "3", "g2"]]
    assert checks.count((run.id, "data.csv")) == 1
    with pytest.raises(ConflictError, match="Saved code artifact changed"):
        read_visual_selection(*scope, chart.name, ids)


def test_collecting_view_reads_staged_outputs_but_verifies_external_sources(saved_csv, monkeypatch):
    _, service, owner, research, run, _ = saved_csv
    staged = run.model_copy(update={"id": "staged", "artifacts": []})
    folder = code._root(service, research, staged.id) / "work" / "outputs"
    folder.mkdir(parents=True)
    request = command()
    request.selections[0].sources.append(
        ViewSource(
            run_id=run.id, artifact_name="data.csv", row_indices=[1], language_key_column="group"
        )
    )
    declaration = request.model_dump_json(exclude={"operation_id"}).encode()
    for name, raw, media in (
        ("data.csv", b"category,value,group\nB,5,g1\nA,4,g2\n", "text/csv"),
        ("local.view.json", declaration, "application/json"),
    ):
        (folder / name).write_bytes(raw)
        staged.artifacts.append(
            code.CodeArtifact(
                name=name,
                media_type=media,
                sha256=sha256(raw).hexdigest(),
                size=len(raw),
                url="/fixture",
            )
        )
    checks = _restore_after_check(monkeypatch, run.id, "data.csv", b"group", b"other")
    attach_views(service, owner, research, staged)
    assert staged.artifacts[-1].view_error is None
    assert staged.artifacts[-1].view.title == "New chart"
    assert checks == [(run.id, "data.csv")]
