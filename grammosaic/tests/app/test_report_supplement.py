"""Only the selected parts of one published edition contribute to reader tables."""

from types import SimpleNamespace

import pytest

from grammosaic.app.report_narrative import report_evidence
from grammosaic.errors import NotFoundError
from grammosaic.research import code
from grammosaic.research.key_comparisons import KeyComparison, read_key_comparisons
from grammosaic.research.knowledge.report import freeze
from grammosaic.research.report_contracts import ProgressReport
from grammosaic.research.report_supplement import sections
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import saved_sample
from tests.fixtures.inquiry import save
from tests.fixtures.knowledge import coding
from tests.fixtures.knowledge import save as save_coding
from tests.fixtures.knowledge import study as study
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients


def _report(rid, targets=(), *, claims=None, **materials):
    return ProgressReport(
        id="published", research_id=rid, title="原版", created_at="2026",
        publication="published", html="private html",
        materials={
            "research": dict(
                id=rid, title="研究", notes="private note", question="", bag=[], version=1,
            ),
            "records": [], "delegations": [],
            "narrative": {"blocks": [{"kind": "paragraph", "claims": claims or [
                {"id": "a", "text": "主张", "evidence_refs": ["used"]},
            ]}]},
            "evidence": [dict(tool="workspace.read", reference="used", workbench_objects=targets)],
            **materials,
        },
    )


def _owned(service, owner, rid, report):
    with service.database.session() as session:
        return sections(session, service.owned(session, owner, rid), report, service=service)


def test_author_tables_and_exact_readings_leave_unrelated_material_out():
    def result(path, label, number):
        return dict(
            run_id="r", manifest="hidden.science.json", uses=[path],
            item=dict(
                key="n", position=1, label=label, kind="rate",
                fields={"point": "value", "raw": "api_key"},
                values={"point": number, "raw": "hidden key"}, interval_status="not_requested",
                source=dict(run_id="r", artifact_name="hidden.csv", sha256="sha", role="data",
                            row_indices=[28]),
                relations=[], references=[],
                diagnostics=[dict(affects="membership", severity="warning", message="条件较窄")],
            ),
        )

    report = _report(
        "mine",
        narrative={"blocks": [dict(
            kind="table", id="a", text="作者表", columns=["记录", "原值", "access_token"],
            rows=[["01", "0.00700", "hidden key"], ["http://127.0.0.1", "/work/inputs/token", ""],
                  ["/opt/hidden/bin", 'api_key="hidden"', ""]],
        )]},
        science=dict(
            results=[result("a", "采用项", 0.21641791044776118), result("b", "另一项", 42)],
            calculations=[dict(
                title="private title", language="python", run_id="r", script_sha256="s",
                artifacts={}, scripts={}, inputs=[], environment={},
                unassigned=[dict(manifest="hidden.science.json", affects="unknown",
                                 severity="note", message="检查权重")],
            )],
        ),
    )
    owned = SimpleNamespace(id="mine", owner_id="alice")
    tables = sections(None, owned, report)
    estimates = next(table for table in tables if table["title"] == "计算详表")
    assert estimates["rows"][0][-1] == "29"
    for table in tables:
        assert table.keys() == {"title", "columns", "rows"}
        for row in table["rows"]:
            assert len(row) == len(table["columns"]) and all(isinstance(v, str) for v in row)
    text = str(tables)
    for key in ("采用项", "0.21641791044776118", "未要求", "0.00700", "条件较窄", "检查权重"):
        assert key in text
    for key in ("private", "hidden", "另一项", "127.0.0.1", "/work/"):
        assert key not in text
    with pytest.raises(NotFoundError):
        sections(None, SimpleNamespace(id="other"), report)
    with pytest.raises(NotFoundError):
        sections(None, owned, report.model_copy(update={"publication": "draft"}))
    report.materials.research.id = "other"
    with pytest.raises(NotFoundError):
        sections(None, owned, report)


@pytest.mark.parametrize(
    "saved_csv", [b"id,x,status\n01,y,ok\n02,n,ok\n03,n,empty\n"], indirect=True,
)
def test_bound_comparison_keeps_its_first_selection_and_checked_members(saved_csv, monkeypatch):
    client, service, owner, rid, run, _ = saved_csv
    root = f"/api/researches/{rid}"
    q = save(client, root, dict(kind="question", text="是否一致？"))
    source = dict(run_id=run.id, artifact_name="data.csv")
    proposal = dict(
        kind="comparison", name="不同记录", question_id=q["id"], reason="对照方向",
        target="差", baseline={"label": "全体"}, alternatives=[{"label": "组内"}],
        selection=dict(
            focus="第一条", unselected="另一项方向相反",
            screens=[dict(**source, selected_rows=[0], unit="条",
                          not_estimated={"column": "status", "values": ["empty"]})],
        ),
    )
    first = save(client, root, proposal)
    save(client, root, dict(proposal, selection={"focus": "以后改选"}), first)
    source_reading = report_evidence("used#/data/inquiry/items/0", {
        "tool": "workspace.read", "data": {"inquiry": {"items": [first]}},
    }, first)
    event = dict(column="x", value="y")
    group = dict(column="id", value="01")
    comparison = KeyComparison(
        kind="baseline_shift", outcome="有", scope="候选",
        member_source=dict(
            **source, event=event, focal=group, target="比例", unit="条", keys=["id"],
        ),
        focal=dict(label="首条", numerator=dict(**source, where=[event, group]),
                   denominator=dict(**source, where=[group])),
        reference=dict(label="所有", numerator=dict(**source, where=[event]), denominator=source),
    )
    report = _report(
        rid, claims=[dict(id="a", evidence_refs=[source_reading.reference],
                          comparison_refs=[{"record_id": "s", "comparison_index": 0}])],
        evidence=[source_reading],
        records=[dict(id="s", kind="evidence", text="", key_comparisons=read_key_comparisons(
            service, owner, rid, [comparison],
        ))],
    )
    reads = []
    original = code.calculation_input

    def checked(*args):
        reads.append(args[-2:])
        return original(*args)

    monkeypatch.setattr(code, "calculation_input", checked)
    output = _owned(service, owner, rid, report)
    assert reads == [(run.id, "data.csv")]
    assert "以后改选" not in str(output) and "另一项方向相反" in str(output)
    summary = next(t for t in output if t["title"].startswith("候选范围"))
    assert summary["rows"] == [["1", "条", "3", "1", "1"]]
    members = next(t for t in output if t["title"].startswith("比较成员"))
    assert [r[0] for r in members["rows"]] == ["01", "02", "03"]
    assert members["rows"][0][1] == "首条及总体"
    assert output[0]["rows"][1][6:8] == ["3", "0.3333333333333333"]
    attempts = next(t for t in output if t["title"].startswith("候选表"))
    assert attempts["rows"] == [
        ["1", "是", "否", "ok"], ["2", "否", "否", "ok"], ["3", "否", "是", "empty"],
    ]
    with service.database.session() as session, pytest.raises(NotFoundError):
        sections(session, SimpleNamespace(id=rid, owner_id="other"), report, service=service)

    csv = code._root(service, rid, run.id) / "work" / "outputs" / "data.csv"
    csv.write_bytes(csv.read_bytes().replace(b"empty", b"altered"))
    after = _owned(service, owner, rid, report)
    assert after[0] == output[0] and summary in after
    assert attempts not in after and members not in after and "altered" not in str(after)
    assert "无法核实候选原表" in str(after) and "比较成员原表无法核实" in str(after)


def test_common_sample_cell_keeps_original_weights_and_both_sides(foundation_app):
    x, g = "grambank:GB043", "dplace:EA076"
    service, owner, rid, ref = saved_sample(foundation_app, [x, g])
    targets = [
        dict(kind="common_sample", id=ref, sample_reading=dict(
            axes=[g, x], cell=["EA076-1", "GB043-1"], metric="row_proportion", weighting=rule,
        )) for rule in ("members", "equal_language")
    ]
    first, second = _owned(service, owner, rid, _report(rid, targets))
    for detail in (first, second):
        assert len(detail["rows"]) == 85
        assert sum(r[3] == "是" for r in detail["rows"]) == 29
    assert [row[:2] for row in first["rows"]] == [row[:2] for row in second["rows"]]
    assert sum(float(r[4]) for r in second["rows"]) == pytest.approx(2743 / 60)
    ref_event = dict(
        kind="common_sample", id=ref,
        sample_reading=dict(estimate=dict(
            outcome_id=x, category="GB043-1", part="reference_event",
            contrast=dict(column=g, reference="EA076-1", comparison="EA076-2"),
        )),
    )
    picked, = _owned(service, owner, rid, _report(rid, [ref_event, ref_event]))
    assert len(picked["rows"]) == 29
    assert all(r[2:4] == ["参照组", "是"] for r in picked["rows"])
    assert [r[5] for r in picked["rows"]] == [r[5] for r in first["rows"] if r[3] == "是"]
    audit = dict(
        kind="common_sample", id=ref,
        sample_reading=dict(audit=dict(
            base="joint", codes=[dict(column_id=g, codes=["EA076-1"])],
        )),
    )
    checked, = _owned(service, owner, rid, _report(rid, [audit]))
    assert "核查选区" in checked["title"]
    assert sorted(r[:2] for r in checked["rows"]) == sorted(r[:2] for r in first["rows"])


def test_coding_adjustments_do_not_disclose_sibling_rows(study):
    first, = save_coding(study, coding(dict(kind="manual", records=[
        dict(language="01", category="N", why="uncited-cell"),
        dict(language="02", category="N", why="uncited-cell"),
    ])))
    selected, = save_coding(study, coding(dict(kind="edition", id=first["id"], adjustments=[
        dict(key=["01"], values=dict(category="Y"), reason="原例可核对"),
        dict(key=["02"], values=dict(category="Y"), reason="不应出现"),
    ])))
    identity = selected["id"]
    editions = freeze(study.service, study.owner, study.id, {identity: ["a"]})
    report = _report(
        study.id, [dict(kind="knowledge", id=identity, row_indices=[0], column="category")],
        science=dict(editions=editions, results=[], calculations=[]),
    )
    output = str(_owned(study.service, study.owner, study.id, report))
    assert "原例可核对" in output and "category=Y" in output
    assert "不应出现" not in output and "uncited-cell" not in output
    target, = report.materials.evidence[0].workbench_objects
    target.column = "language"
    keys = str(_owned(study.service, study.owner, study.id, report))
    assert "language=01" in keys and "原例可核对" not in keys
    target.column = "category"
    report.materials.science.editions[0].table_sha256 = "wrong"
    partial = str(_owned(study.service, study.owner, study.id, report))
    assert "编码依据" in partial and "未取得" in partial and "原例可核对" not in partial


@pytest.mark.parametrize("mode", ["count_columns", "member_columns"])
def test_shared_frozen_plot_preserves_rows_and_count_semantics(mode):
    columns = ["rate", "a", "b"]
    data = dict(
        columns=columns, row_indices=[2, 8], rows=[["0", "0", "3"], ["0.60", "3", "5"]],
        sha256="verified", **{mode: ["a", "b"]},
    )
    report = _report(
        "mine",
        narrative={"blocks": [
            dict(id="b", kind="artifact", run_id="run", name="b", caption="组间差异"),
        ]},
        code_artifacts=[
            dict(run_id="run", name="a", chart_data_key="shared", chart_data=data),
            dict(run_id="run", name="b", chart_data_key="shared", chart_source_sha256="verified",
                 chart_data_columns=["rate"]),
            dict(run_id="run", name="c", chart_data_key="other", chart_data={"unused": True}),
        ],
    )
    owned = SimpleNamespace(id="mine", owner_id="alice")
    table, = sections(None, owned, report)
    assert "组间差异" in table["title"]
    assert table["rows"] == [["3", "0", "0", "3"], ["9", "0.60", "3", "5"]]
    expected = "核验分母" if mode == "count_columns" else "分母关联行数"
    assert table["columns"][-1] == expected
    report.materials.code_artifacts[1]["chart_source_sha256"] = "wrong"
    gap, = sections(None, owned, report)
    assert "无法核实" in str(gap)


def test_judgment_is_bound_to_one_application_and_references_obey_study_scope():
    def use(question, decision, reason):
        return dict(
            record_id="j", question_id=question, question=question, decision_id=decision,
            scope_basis="frozen", decision="apply", reason=reason, origin={"actor": "user"},
        )

    def receipt(identity, rid, label):
        return dict(
            research_id=rid, tool="code.artifact", reference=identity, value="private",
            quantities=[dict(
                reference=identity, kind="table_cell", semantics=dict(label=label),
                values=dict(value="001"), context={},
            )],
        )

    report = _report(
        "mine",
        claims=[dict(id="a", judgment_uses=[dict(record_id="j", use="historical")],
                     source_refs=["s"], result_refs=["r"], evidence_refs=["foreign"])],
        records=[dict(
            id="j", kind="evidence", title="按语支比较", text="private",
            question_uses=[use("q", "later", "后来采用"), use("other", "d", "另一项"),
                           use("q", "d", "当时理由")],
        )],
        judgment_citations=[dict(claim_path="a", record_id="j", use="historical", question_id="q",
                                 decision_id="d", scope_limit="限定范围")],
        evidence=[receipt("s", "mine", "取样"), receipt("r", "mine", "候选值"),
                  receipt("unused", "mine", "未引用"), receipt("foreign", "other", "另一研究")],
    )
    text = str(sections(None, SimpleNamespace(id="mine", owner_id="alice"), report))
    for label in ("历史判断", "当时理由", "限定范围", "取样", "候选值", "001"):
        assert label in text
    for unused in ("后来采用", "另一项", "未引用", "另一研究", "private"):
        assert unused not in text


def test_chart_member_positions_use_frozen_bindings_and_verified_original(clients):
    from grammosaic.app.code_reports import collect_artifacts
    from grammosaic.research.code_views import SaveChart, save_chart
    from grammosaic.research.report_content import ReportDraft
    from tests.fixtures.record_links import run, upload
    from tests.fixtures.workspace import create

    client, _, _ = clients
    rid = create(client)["id"]
    root = f"/api/researches/{rid}"
    service = client.app.state.research
    owner = client.get("/api/auth/me").json()["id"]
    source = upload(client, root, b"station\tglottocode\tkey\tauth_token\n"
                    b"A\thidden\t001\tprivate-key\nB\thidden\t002\tprivate-key\n"
                    b"C\thidden\t003\tprivate-key\nD\thidden\t004\tprivate-key\n")
    roles = {"yes": "numerator", "all": "denominator", "out": "excluded"}
    result = run(
        client, root, [dict(kind="upload", name="raw", file_id=source["id"])],
        r"""open("outputs/group.csv","w").write(
    'g,pct,yes,all,out\nX,66.7,"[2,0,2]","[3,2,0]",[1]\nY,0,[],[3],[]\n')
""",
        *[dict(name="raw", output="group.csv", source_rows_column=col) for col in roles],
    )

    def chart(name, **fields):
        command = SaveChart(
            operation_id=name, title=name, chart=dict(
                kind="bar", source=dict(artifact_name="group.csv"), x="g", y="pct",
                member_links=[dict(
                    source_rows_column=k, member_role=v, member_unit="站点", **fields
                ) for k, v in roles.items()],
            ),
        )
        return save_chart(service, owner, rid, result["id"], command)

    def published(item):
        draft = ReportDraft(title="图", blocks=[
            dict(kind="artifact", name=item.name, run_id=result["id"], caption="站点比例"),
        ])
        artifacts = collect_artifacts(service, owner, rid, draft)
        return _report(rid, narrative=draft, code_artifacts=artifacts)

    report = published(chart("original"))
    revised = published(chart("new", language_key_column="key"))
    detail = _owned(service, owner, rid, report)
    assert detail[-1]["title"].startswith("图中成员定位"), detail[-1]
    rows = detail[-1]["rows"]
    assert [(r[0], r[2], r[6]) for r in rows] == [
        ("X", "分子", "3、1"), ("X", "完整分母", "4、3、1"), ("X", "排除", "2"),
        ("Y", "完整分母", "4"), ("Y", "分子", "空集"), ("Y", "排除", "空集"),
    ]
    assert all(r[5] == source["sha256"][:16] and r[7] == "" for r in rows)
    assert "hidden" not in str(detail)
    with_keys = _owned(service, owner, rid, revised)[-1]
    assert with_keys["rows"][0][7] == '3　{"key": "003"}\n1　{"key": "001"}'
    assert "hidden" not in str(with_keys)
    restricted = published(chart("credential", language_key_column="auth_token"))
    withheld = str(_owned(service, owner, rid, restricted))
    assert "未列成员定位" in withheld and "private-key" not in withheld
    for field in ("borrowed", "image_dependencies"):
        copy = revised.model_copy(deep=True)
        original, = copy.materials.code_artifacts[0]["execution"]["resolved_files"]
        original["provenance"][field] = True
        blocked = str(_owned(service, owner, rid, copy))
        assert "未列成员定位" in blocked and "003" not in blocked and "private-key" not in blocked
    figure, = report.materials.code_artifacts
    figure["chart_marks"]["row:0"] = [1]
    assert "未列成员定位" in str(_owned(service, owner, rid, report))
    figure["chart_marks"]["row:0"] = [0]
    mounted, = figure["execution"]["resolved_files"]
    mounted["provenance"]["upload"]["sha256"] = "a" * 64
    assert "未列成员定位" in str(_owned(service, owner, rid, report))


def test_explicit_chart_member_source_uses_only_its_declared_keys(saved_csv):
    from grammosaic.app.code_reports import collect_artifacts
    from grammosaic.research.code_views import SaveChart, save_chart
    from grammosaic.research.report_content import ReportDraft
    from tests.fixtures.saved_chart import add_csv

    _, service, owner, rid, run, _ = saved_csv
    add_csv(service, run, "members.csv",
            b"id,glottocode,other\nL02,secret-glot,secret-text\nL01,secret-glot,secret-text\n")
    saved = save_chart(service, owner, rid, run.id, SaveChart(
        operation_id="explicit", title="按语言统计",
        chart=dict(kind="bar", source={"artifact_name": "data.csv"}, x="category", y="value"),
        selections=[dict(id="b", label="第一类", unit="条", sources=[
            dict(artifact_name="data.csv", row_indices=[0]),
            dict(artifact_name="members.csv", row_indices=[1, 0], sample_members=True,
                 member_role="denominator", member_unit="语言", language_key_column="id"),
        ])],
    ))
    draft = ReportDraft(title="表", blocks=[
        dict(kind="artifact", name=saved.name, run_id=run.id, caption="语言数"),
    ])
    artifacts = collect_artifacts(service, owner, rid, draft)
    report = _report(rid, narrative=draft, code_artifacts=artifacts)
    rows = _owned(service, owner, rid, report)[-1]["rows"]
    assert len(rows) == 1 and rows[0][6] == "2、1"
    assert rows[0][7] == '2　{"id": "L01"}\n1　{"id": "L02"}'
    assert "secret" not in str(rows)
    for artifact in report.materials.code_artifacts[0]["execution"]["artifacts"]:
        if artifact["name"] == "members.csv":
            artifact["sha256"] = "a" * 64
    assert "未列成员定位" in str(_owned(service, owner, rid, report))
