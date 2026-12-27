"""Audit actual observations independently of how many rows share a language."""

import csv
import json

import pytest
from research_methods.method_references import method_references
from research_methods.sampling import stratified_draws

from grammosaic.errors import InvalidInputError
from grammosaic.research import code, code_results
from grammosaic.research.sample_validation import sensitivity
from grammosaic.research.sample_views import write_draws
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op


def test_same_column_is_not_a_contrast_under_either_identifier(foundation_app):
    client, service = foundation_app
    target, group = "grambank:GB059", "dplace:EA066"
    study, root, owner, materials = setup_study(client, service, [target, group])
    a, b = (materials[name]["id"] for name in (target, group))
    response = client.post(
        root + "/samples/form",
        json={"mode": "freeze", "uses": [dict(label="both", material_ids=[a, b])]},
    )
    assert response.is_success, response.text
    sample = response.json()["joint"]["sample_ref"]
    for x, y in ((a, a), (a, target), (target, a)):
        args = dict(
            baseline=dict(label="original", sample_ref=sample),
            alternatives=[dict(label="other", sample_ref=sample, weighting="equal_language")],
            question="contrast",
            target_column=x,
            category="GB059-1",
            contrast=dict(column=y, reference="GB059-0", comparison="GB059-1"),
            bootstrap_replicates=10,
        )
        with pytest.raises(InvalidInputError, match="separate outcome"):
            sensitivity(service, owner, study, args)
    args.update(contrast=dict(column=group, reference="EA066-1", comparison="EA066-2"))
    result = sensitivity(service, owner, study, args)
    info = result["alternatives"]["other"]["bootstrap"]
    assert "trace" not in info
    for arm in info["support"]["baseline"]["arms"]:
        assert arm["languages"] == arm["observations"] > 0


def test_replaced_same_language_row_cannot_be_published(tmp_path):
    original = [
        dict(language="shos1248", society="Nd34", ea="EA066-1"),
        dict(language="shos1248", society="Nd45", ea="EA066-2"),
    ]
    study = stratified_draws(
        original,
        unit="language",
        replacement=True,
        quota=2,
        repeats=5,
        seed=123,
        estimate=lambda ix: sum(original[i]["ea"] == "EA066-1" for i in ix) / len(ix),
    )

    def write(frame):
        write_draws(
            frame, {"S": study}, quantity="频率", targets={"S": "所有记录"}, directory=tmp_path
        )

    with pytest.raises(ValueError, match="original input"):
        write([original[0], dict(language="shos1248", society="Nd35", ea="EA066-1")])
    for target in (None, " "):
        with pytest.raises(ValueError, match="target"):
            write_draws(
                original, {"S": study}, quantity="频率", targets={"S": target}, directory=tmp_path
            )
    assert not list(tmp_path.iterdir())
    write([dict(r, language_label="Shoshoni") for r in original])
    with (tmp_path / "sampling.draws.csv").open() as f:
        draws = list(csv.DictReader(f))
    assert len(draws) == 5 and all(json.loads(d["member_rows"]) == [0, 1, 0, 1] for d in draws)


def test_repeated_records_remain_descriptive_in_scientific_readings(clients):
    client, *_ = clients
    scope = client.app.state.research, client.get("/api/auth/me").json()["id"], create(client)["id"]
    script = """
from research_methods.method_references import method_references
from research_methods.sensitivity import compare_sensitivity
from grammosaic.research.sample_views import write_draws

rows=[dict(unit_key=str(i),group='A' if i<12 else 'B',language_id='A' if i<12 else str(i),
            weight=1,value=int(i<12)) for i in range(30)]
r=compare_sensitivity(rows,{'copy':rows},target_key='share',contrast=('B','A'),
    bootstrap_replicates=499,keep_draws=True)['alternatives']['copy']['bootstrap']['trace']
write_draws(r['frame'],r['series'],quantity='差异',targets={k:k for k in r['series']},
            references=iter(method_references('bootstrap')))
"""
    run = code.execute(*scope, code.CodeCommand(**op(title="抽样", language="python", code=script)))
    assert run.status == "succeeded", (run.error, run.stderr)
    result = code_results.read_results(*scope, run.id, "sampling.science.json")
    assert not result.unreadable
    base, alt, delta = result.items
    for item in result.items:
        assert [r.url for r in item.references] == [method_references("bootstrap")[0]["url"]]
    for item in (base, alt):
        assert item.values["point"] == 1
        assert item.interval_status == "unsupported"
        assert "lower" not in item.values
        assert item.values["estimated"] == 323
        assert {r.role for r in item.relations} >= {"members", "draws", "design"}
    assert delta.values["point"] == 0 and delta.interval_status == "not_requested"
    assert "相减必为零" in delta.scope
