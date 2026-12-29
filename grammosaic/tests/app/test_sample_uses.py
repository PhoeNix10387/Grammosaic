"""Follow current question uses and actual mounts without treating attachment as execution."""

from uuid import uuid4

from grammosaic.research.sample_uses import SampleLinks, sample_uses
from grammosaic.storage.workspace import CodeRunRow, CommonSampleRow
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study
from tests.fixtures.inquiry import ok, save, seed
from tests.fixtures.workspace import op


def links(service, owner, study):
    with service.database.session() as session:
        return sample_uses(session, service.owned(session, owner, study))


def test_shared_analysis_has_question_specific_roles_and_traceable_intermediate_files(
    foundation_app,
):
    client, service = foundation_app
    columns = ["grambank:GB079", "dplace:SCCS787"]
    study, root, owner, materials = setup_study(client, service, columns)
    a, b = [materials[v]["id"] for v in columns]
    shared = ok(client.post(root + "/analyses", json=op(title="共同分析")))["id"]
    q1_use = dict(analysis_id=shared, role="support", purpose="按配对记录核对")
    q1 = save(client, root, dict(kind="question", text="哪些记录有编码？", uses=[q1_use]))
    design = ok(
        client.post(
            root + "/samples/form",
            json=dict(
                mode="freeze",
                question_id=q1["id"],
                uses=[
                    dict(label="pairs", material_ids=[a, b]),
                    dict(label="languages", material_ids=[a]),
                ],
            ),
        )
    )
    ref = design["joint"]["sample_ref"]
    assert design["joint"]["members"] == 74
    attached = ok(
        client.post(root + "/analyses", json=op(title="仅挂靠", common_sample_refs=[ref]))
    )["id"]
    seed(
        service,
        study,
        "citation",
        [
            dict(
                kind="common_sample",
                id=ref,
                sample_reading=dict(weighting="equal_language"),
            )
        ],
    )

    def run(title, files, code, *uses, selection="全部"):
        result = ok(
            client.post(
                root + "/code-runs",
                json=op(
                    title=title,
                    analysis_id=shared,
                    language="python",
                    code=code,
                    files=files,
                    science_choices=dict(
                        estimand="记录数",
                        sample_selection=selection,
                        weighting="脚本中的规则",
                        method="保存后复核",
                        calculation_inputs=list(uses),
                    ),
                ),
            )
        )
        assert result["status"] == "succeeded", result.get("error")
        return result["id"]

    mount = dict(kind="common_sample", name="pairs", sample_ref=ref)
    first = run(
        "原表",
        [
            dict(mount, design=design["uses"][0]["selection"]["design"]),
            dict(mount, name="available", sample_ref=ref + "/exact_glottocode"),
        ],
        """import json, csv
pairs = json.load(open('files/pairs'))['members']
with open('outputs/detail.csv', 'w') as f:
    w = csv.writer(f).writerow
    w(['language', 'society'])
    for row in pairs:
        w([row['language_key'], row['society_key']])
with open('outputs/summary.csv', 'w') as f:
    w = csv.writer(f).writerow
    w(['n', 'records'])
    w([len(pairs), json.dumps(list(range(len(pairs))))])
open('outputs/unrelated.csv','w').write('value\\n1\\n')
""",
        dict(name="pairs", output="detail.csv"),
        dict(name="outputs/detail.csv", output="summary.csv", source_rows_column="records"),
        dict(name="available", output="not-produced.csv"),
    )
    table = dict(run_id=first, artifact_name="detail.csv")
    q2_use = dict(analysis_id=shared, role="check", purpose="对照语言贡献", table=table)
    q2 = save(client, root, dict(kind="question", text="语言重复了几次？", uses=[q2_use]))
    second = run(
        "换权重",
        [
            dict(mount, weighting="equal_language"),
            dict(
                mount,
                name="filtered",
                audit=dict(
                    base="joint",
                    codes=[
                        dict(
                            column_id=a,
                            codes=["GB079-0"],
                        )
                    ],
                ),
            ),
        ],
        """import json
pairs = json.load(open("files/pairs"))["members"]
filtered = json.load(open("files/filtered"))["rows"]
assert len(pairs) == 74 and len(filtered) == 17
print(sum(p["weight"] for p in pairs), len(filtered))""",
        dict(name="pairs", output="stdout"),
        dict(name="filtered", output="stdout"),
    )
    last = run(
        "原表重选",
        [
            dict(name="subset", kind="artifact", **table, row_indices=[2, 0]),
            dict(name="totals", kind="artifact", run_id=first, artifact_name="summary.csv"),
            dict(name="other", kind="artifact", run_id=first, artifact_name="unrelated.csv"),
        ],
        """import csv
rows = list(csv.DictReader(open('files/subset')))
assert len(rows) == 2
print(rows[1]['language'])""",
        dict(name="subset", output="stdout", row_indices=[1]),
        selection="原表第 3、1 行中第二条",
    )

    value = links(service, owner, study)
    by_analysis = {a.analysis_id: a for a in value.analyses}
    assert by_analysis[attached].attached_refs == [ref]
    assert by_analysis[shared].attached_refs == []
    uses = {u.question_id: u for u in by_analysis[shared].questions}
    assert {key: (u.role, u.purpose) for key, u in uses.items()} == {
        q1["id"]: ("support", "按配对记录核对"),
        q2["id"]: ("check", "对照语言贡献"),
    }
    assert uses[q1["id"]].table is None and uses[q2["id"]].table.model_dump() == table
    assert {r.analysis_id for r in value.runs} == {shared}
    by_id = {r.run_id: {m.name: m for m in r.inputs} for r in value.runs}
    assert set(by_id) == {first, second, last}
    original, later = by_id[first]["pairs"], by_id[second]["pairs"]
    assert original.sample_ref == later.sample_ref == ref
    assert original.weighting == "members" and later.weighting == "equal_language"
    assert original.sample_reading.design.design_ref == design["design_ref"]
    assert [o.name for o in original.outputs] == ["detail.csv"]
    assert by_id[first]["available"].sample_ref == ref + "/exact_glottocode"
    assert not by_id[first]["available"].outputs
    sibling = by_id[first]["outputs/detail.csv"]
    assert sibling.source.model_dump() == table and sibling.outputs[0].name == "summary.csv"
    assert sibling.outputs[0].source_rows_column == "records"
    assert by_id[second]["filtered"].selected_rows == 17
    assert by_id[second]["filtered"].sample_reading.audit.codes[0].codes == ["GB079-0"]
    assert set(by_id[last]) == {"subset", "totals"}
    recalculated = by_id[last]["subset"]
    assert recalculated.source.model_dump() == table and recalculated.selected_rows == 2
    assert recalculated.outputs[0].selected_rows == 1 and recalculated.weighting is None
    assert by_id[last]["totals"].source.artifact_name == "summary.csv"
    assert by_id[last]["totals"].outputs == []
    assert (
        next(r for r in value.runs if r.run_id == last).sample_selection == "原表第 3、1 行中第二条"
    )
    (citation,) = value.citations
    assert citation.record_id == "citation" and citation.role == "evidence"
    assert citation.target_reading.weighting == "equal_language"
    assert {d.use: d.sample_ref for d in value.designs} == {
        u["label"]: u["sample_ref"] for u in design["uses"]
    }
    assert {d.question_id for d in value.designs} == {q1["id"]}
    serialized = value.model_dump_json()
    assert all(
        s not in serialized for s in ("language_key", "import json", "unrelated.csv", "row_indices")
    )
    ok(client.patch(root + "/analyses/" + shared, json=op(title="改名后")))
    save(client, root, dict(kind="question", text="改题后", uses=[q1_use]), q1)
    renamed = links(service, owner, study)
    assert ok(client.get(root + "/materials/uses")) == renamed.model_dump(
        mode="json",
        exclude_none=True,
    )
    edited = next(a for a in renamed.analyses if a.analysis_id == shared)
    assert edited.title == "改名后"
    assert next(u for u in edited.questions if u.question_id == q1["id"]).text == "改题后"
    assert renamed.runs == value.runs and renamed.designs == value.designs
    assert renamed.citations == value.citations


def test_reused_pairing_and_study_isolation(foundation_app):
    client, service = foundation_app
    columns = ["grambank:GB079", "dplace:SCCS787", "grambank:GB059"]
    study, root, owner, materials = setup_study(client, service, columns)
    a, b, c = [materials[v]["id"] for v in columns]

    def freeze(ids, **extra):
        result = ok(
            client.post(
                root + "/samples/form",
                json=dict(mode="freeze", uses=[dict(label="pair", material_ids=ids)], **extra),
            )
        )
        return result["joint"]["sample_ref"]

    first = freeze([a, b])
    new = freeze([b, c], pairing_from=dict(sample_ref=first))
    other, _, _, _ = setup_study(client, service, columns)
    with service.database.session() as session:
        session.add(
            CodeRunRow(
                id=uuid4().hex,
                research_id=other,
                operation_id="unrelated",
                payload={
                    "status": "succeeded",
                    "title": "Foreign",
                    "resolved_files": [
                        dict(kind="common_sample", name="same", provenance=dict(sample_ref=first))
                    ],
                },
            )
        )
        session.commit()
    result = links(service, owner, study)
    (reuse,) = result.reuse
    assert reuse.from_ref == first and reuse.sample_ref == new
    assert result.runs == [] and result.analyses == []
    assert links(service, owner, other) == SampleLinks()


def test_analysis_accepts_a_named_restriction_only_if_the_parent_provides_it(foundation_app):
    client, service = foundation_app
    columns = ["grambank:GB043", "dplace:EA076"]
    study, root, owner, materials = setup_study(client, service, columns)
    a, b = [materials[v]["id"] for v in columns]
    design = ok(
        client.post(
            root + "/samples/form",
            json=dict(
                mode="freeze",
                uses=[
                    dict(label="paired", material_ids=[a, b]),
                    dict(label="single", material_ids=[a]),
                ],
            ),
        )
    )
    ref = design["joint"]["sample_ref"]
    exact = ref + "/exact_glottocode"
    attachment = ok(
        client.post(root + "/analyses", json=op(title="精确匹配", common_sample_refs=[exact]))
    )
    assert attachment["common_sample_refs"] == [exact]
    assert links(service, owner, study).analyses[0].attached_refs == [exact]
    single = design["uses"][1]["sample_ref"]
    _, other_root, _, _ = setup_study(client, service, columns)
    for where, invalid in (
        (root, ref + "/missing"),
        (root, single + "/exact_glottocode"),
        (other_root, exact),
    ):
        assert (
            client.post(
                where + "/analyses", json=op(title="不可用", common_sample_refs=[invalid])
            ).status_code
            == 404
        )


def test_only_bound_and_published_inputs_reach_subsequent_runs(foundation_app, monkeypatch):
    client, service = foundation_app
    study, root, _, _ = setup_study(client, service, ["wals:81A"])
    ref = "sample:source"
    address = dict(kind="common_sample", id=ref, sample_reading=dict(weighting="members"))
    with service.database.session() as session:
        session.add(
            CommonSampleRow(
                research_id=study,
                ref=ref,
                members=b"unreadable members",
                basis={"counts": {"all": {"count": 5}}},
            )
        )

        def store(identity, **payload):
            session.add(
                CodeRunRow(
                    id=identity,
                    research_id=study,
                    operation_id=identity,
                    payload={
                        "title": identity,
                        "status": "succeeded",
                        "code": "ignored",
                        **payload,
                    },
                )
            )

        direct = dict(kind="common_sample", name="source", provenance=dict(sample_ref=ref))
        store(
            "failed",
            status="failed",
            resolved_files=[direct],
            artifacts=[dict(name="result.csv")],
            science_choices=dict(calculation_inputs=[dict(name="source", output="result.csv")]),
        )
        store(
            "unlinked",
            resolved_files=[
                dict(
                    kind="artifact",
                    name="source",
                    provenance=dict(
                        run_id="failed",
                        artifact=dict(name="result.csv"),
                    ),
                )
            ],
        )
        store(
            "values",
            input_manifest=[dict(name="valid")],
            source_refs=[
                dict(name="no-such-value", locations=[address]),
                dict(name="valid", locations=[None, {}, address, dict(address, id="other")]),
                dict(name="valid", locations=123),
            ],
        )
        store(
            "cycle",
            resolved_files=[direct],
            artifacts=[dict(name="a.csv"), dict(name="b.csv")],
            science_choices=dict(
                calculation_inputs=[
                    dict(name="source", output="a.csv"),
                    dict(name="outputs/a.csv", output="b.csv", source_rows_column="from_a"),
                    dict(name="outputs/b.csv", output="a.csv", source_rows_column="from_b"),
                ]
            ),
        )
        session.commit()

    def unexpected_read(*args):
        raise AssertionError("No sample targets or citations to project")

    monkeypatch.setattr("grammosaic.research.sample_uses.read_record_relations", unexpected_read)
    runs = {r["run_id"]: r for r in ok(client.get(root + "/materials/uses"))["runs"]}
    assert set(runs) == {"failed", "values", "cycle"}
    assert runs["failed"]["inputs"][0]["outputs"] == []
    (value,) = runs["values"]["inputs"]
    assert value["name"] == "valid" and value["kind"] == "value" and value["sample_ref"] == ref
    assert [i["name"] for i in runs["cycle"]["inputs"]] == [
        "source",
        "outputs/a.csv",
        "outputs/b.csv",
    ]


def test_material_runs_preserve_the_mounted_version_and_do_not_require_a_saved_sample(
    foundation_app,
):
    client, service = foundation_app
    study, root, owner, selected = setup_study(client, service, ["grambank:GB043"])
    material = selected["grambank:GB043"]
    analysis = ok(client.post(root + "/analyses", json=op(title="编码分布")))
    run = ok(
        client.post(
            root + "/code-runs",
            json=op(
                title="查看变量",
                analysis_id=analysis["id"],
                language="python",
                files=[
                    dict(kind=kind, name=name, material_ids=[material["id"]])
                    for kind, name in (("materials", "data.json"), ("context", "meta.json"))
                ],
                code="""import json,csv
data=json.load(open('files/data.json'))
with open('outputs/summary.csv','w') as f:
    writer=csv.writer(f)
    writer.writerow(['n'])
    writer.writerow([len(data)])
open('outputs/n.csv','w').write('source_row\\n0\\n')
""",
                science_choices=dict(
                    estimand="原始编码表大小",
                    sample_selection="挂载的完整原始编码表",
                    weighting="逐项计数",
                    method="读取挂载文件",
                    calculation_inputs=[
                        dict(name="data.json", output="summary.csv"),
                        dict(
                            name="outputs/summary.csv",
                            output="n.csv",
                            source_rows_column="source_row",
                        ),
                    ],
                ),
            ),
        )
    )
    assert run["status"] == "succeeded", run.get("error")
    updated = ok(
        client.post(
            root + "/materials/categories",
            json=op(material_id=material["id"], included_codes=["GB043-1"]),
        )
    )
    assert updated["materials"][0]["adoption"] != material["adoption"]
    data = links(service, owner, study)
    assert [a.analysis_id for a in data.analyses] == [analysis["id"]]
    (usage,) = data.runs
    assert not usage.inputs
    assert all(v.adoption.model_dump() == material["adoption"] for v in usage.materials)
    by_name = {v.name: v for v in usage.materials}
    assert not by_name["meta.json"].outputs
    assert by_name["data.json"].outputs[0].name == "summary.csv"
    assert by_name["outputs/summary.csv"].source.run_id == run["id"]
    assert by_name["outputs/summary.csv"].outputs[0].name == "n.csv"
