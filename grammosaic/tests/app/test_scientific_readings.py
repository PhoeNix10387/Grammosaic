"""The host binds a scientific declaration locally without assuming a package or estimator."""

import json

import pytest

from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.errors import InvalidInputError, NotFoundError
from grammosaic.research import code, code_results, evidence_trace
from grammosaic.research.objects import RecordTarget
from tests.fixtures.workspace import clients, create, op  # noqa: F401


@pytest.fixture
def analysis(clients):  # noqa: F811
    client, visitor, _ = clients
    app = client.app.state
    scope = (
        app.research,
        client.get("/api/auth/me").json()["id"],
        create(client)["id"],
    )
    tools = ResearchTools(scope[0], app.assistant.config)
    ctx = tools.begin(*scope[1:])

    def execute(program, language="python", **args):
        run = code.execute(
            *scope,
            code.CodeCommand(
                **op(title="Unregistered estimator", code=program, language=language, **args)
            ),
        )
        assert run.status == "succeeded", (run.stderr, run.error)
        return run

    def read(run, name="study.science.json", **args):
        receipt = tools.call(ctx, "code.artifact", {"run_id": run, "name": name, **args})
        assert receipt.status == "ok", receipt
        return receipt.data["value"]

    try:
        yield scope, execute, read, client, visitor
    finally:
        tools.close()


def test_source_pointer_and_subset_return_to_the_exact_original_record(analysis):
    scope, run, read, client, visitor = analysis
    program = r"""
import json
from research_methods.results import save_results
open('outputs/raw.csv','w').write('name,value,lo,hi\nA,0,0,1\n"two\nlines",4,2,8\nC,9,8,10\n')
json.dump({'a/b': [{'~value': 12}]},open('outputs/fitted.json','w'))
save_results('outputs/study.science.json', title='Outcomes',
             items=[dict(key='x',label='One estimate',kind='estimate',
                         source=dict(file='raw.csv',rows=[1]),
                         fields=dict(point='value',lower='lo',upper='hi'),
                         relations=[dict(role='members',source=dict(file='raw.csv',rows=[2,1])),
                                    dict(role='fit',source=dict(file='fitted.json',pointer='/a~1b/0/~0value'))])])
"""
    a = run(program)
    assert read(a.id)["results"]["items"][0]["read"]["arguments"]["result_keys"] == ["x"]
    x = read(a.id, result_keys=["x"])["results"]["items"][0]
    assert x["values"] == {"point": "4", "lower": "2", "upper": "8"}
    assert read(**{"run": a.id}, name="fitted.json", pointer="/a~1b/0/~0value")["part"] == 12
    selected = x["relations"][0]
    assert selected["records"] == 2 and "row_indices" not in selected["mount"]
    assert selected["mount"]["source_pointer"] == "/items/0/relations/0/source"
    linked = read(**{"run": a.id}, source_pointer=selected["mount"]["source_pointer"])
    assert linked["name"] == "raw.csv"
    api = f"/api/researches/{a.research_id}/code-runs/{a.id}/results/study.science.json"
    assert client.get(api).json()["items"][0]["values"] == x["values"]
    assert visitor.get(api).status_code == 404
    trace = evidence_trace.read_trace(*scope, RecordTarget(**x["record_target"]))
    assert trace.original["scientific_result"]["items"][0]["key"] == "x"
    assert trace.inputs[0].target.row_indices == [1]
    b = run(
        r"""
import csv,json
t=list(csv.DictReader(open('files/related_0')))
assert t[0]['name']=='C' and t[1]['name']=='two\nlines'
assert json.load(open('files/related_1'))==12
open('outputs/derived.csv','w').write('value\n'+t[0]['value'])
""",
        files=[r["mount"] for r in x["relations"]],
        science_choices={
            "method": "first",
            "sample_selection": "first submitted row",
            "estimand": "value",
            "weighting": "one record",
            "calculation_inputs": [
                {"name": "related_0", "output": "derived.csv", "row_indices": [0]}
            ],
        },
    )
    trace = evidence_trace.read_trace(
        *scope, RecordTarget(kind="code", id=b.id, artifact_name="derived.csv")
    )
    declared = [t.target for t in trace.inputs if t.role == "declared"]
    assert len(declared) == 1 and declared[0].row_indices == [2] and declared[0].id == a.id


def test_calculation_records_are_relative_to_the_mount_and_trace_to_saved_rows(analysis):
    scope, run, *_ = analysis
    origin = run(r"open('outputs/raw.csv','w').write('id,value\nA,1\nB,2\nC,3\nD,4\n')")
    subset = dict(
        kind="artifact",
        name="subset",
        run_id=origin.id,
        artifact_name="raw.csv",
        row_indices=[3, 1],
    )
    program = """import csv
rows = list(csv.DictReader(open('files/subset')))
print(rows[0]['id'])
open('outputs/all.csv','w').write(open('files/subset').read())
"""

    def command(index):
        return code.CodeCommand(
            **op(
                title="Subset in requested order",
                language="python",
                code=program,
                files=[subset],
                science_choices={
                    "method": "Read the first mounted record and export the full mount",
                    "sample_selection": "Two named rows",
                    "estimand": "Identifier",
                    "weighting": "One per row",
                    "calculation_inputs": [
                        {"name": "subset", "output": "stdout", "row_indices": [index]},
                        {"name": "subset", "output": "all.csv"},
                    ],
                },
            )
        )

    failed = code.execute(*scope, command(3))
    assert failed.status == "failed" and failed.started_at is None
    assert "subset" in failed.error and "从 0" in failed.error
    result = code.execute(*scope, command(0))
    assert result.status == "succeeded" and result.stdout.strip() == "D"
    for output, original_rows in [
        ({"pointer": "/stdout"}, [3]),
        ({"artifact_name": "all.csv"}, [3, 1]),
    ]:
        target = RecordTarget(kind="code", id=result.id, **output)
        declared = [
            x.target
            for x in evidence_trace.read_trace(*scope, target).inputs
            if x.role == "declared"
        ]
        assert declared == [
            RecordTarget(
                kind="code", id=origin.id, artifact_name="raw.csv", row_indices=original_rows
            )
        ]


def test_item_only_diagnostics_do_not_invalidate_other_estimates(analysis):
    scope, run, read, _, _ = analysis
    program = r"""
import json
open('outputs/data.csv','w').write('a,b,c\n3,1,4\n1e-9,1e-10,1e-8\n2,,\n')
def item(k,i,**fields):
 return dict(key=k,kind='estimate',label='Contrast '+k,source=dict(file='data.csv',rows=[i]),
             fields=dict(point='a',lower='b',upper='c'),**fields)
json.dump({'title':'test','items':[
    item('first',0),
    item('second',1,point_status='no_finite_estimate',diagnostics=[
         dict(affects='point',message='Empty event cell')]),
    item('third',2,interval_status='unsupported'),
    item('fourth',5)],
    'unassigned':[dict(affects='unknown',message='message without trace')]},
   open('outputs/study.science.json','w'))
open('outputs/corrupt.science.json','w').write('not json')
open('outputs/unlabelled.dat','wb').write(b'x')
"""
    first = run(program)
    summary = next(a for a in first.artifacts if a.name == "study.science.json").science
    assert (summary.count, summary.restricted, summary.unassigned, summary.unreadable) == (
        3,
        2,
        1,
        1,
    )
    assert next(a for a in first.artifacts if a.name == "corrupt.science.json").view_error
    assert next(a for a in first.artifacts if a.name == "unlabelled.dat").science is None
    sheet = read(first.id, result_keys=["first", "second", "third"])["results"]
    assert len(sheet["unassigned_run_diagnostics"]) == 1
    a, b, c = sheet["items"]
    assert a["values"]["upper"] == "4" and a["diagnostics"] == []
    assert b["values"] == {} and b["point_status"] == "no_finite_estimate"
    assert c["values"] == {"point": "2"} and c["interval_status"] == "unsupported"
    assert read(first.id, name="data.csv", row_indices=[1])["selection"]["rows"][0][0] == "1e-9"
    second = run(program.replace("3,1,4", "3,1,6"))
    delta = read(
        second.id,
        result_keys=["first"],
        compare_with={
            "run_id": first.id,
            "name": "study.science.json",
        },
    )["comparison"]
    assert delta["shared"][0]["values_changed"] == {"upper": {"before": "4", "after": "6"}}
    with pytest.raises(NotFoundError):
        code_results.read_results(*scope, first.id, "study.science.json", ["other"])


def test_r_and_explicit_cross_run_sources_have_the_same_reader(analysis):
    scope, run, read, *_ = analysis
    original = run(
        """
source(Sys.getenv("RESEARCH_RESULTS_R"))
write.csv(data.frame(y=c(1,3)), 'outputs/m.csv', row.names=FALSE)
save_results("outputs/study.science.json", "R", list(
 list(key="x",label="original",kind="estimate",source=list(file="m.csv",rows=1),
 fields=c(point="y"))))
""",
        language="r",
    )
    assert read(original.id, result_keys=["x"])["results"]["items"][0]["values"]["point"] == "3"
    mapping = {
        "title": "New reading",
        "items": [
            {
                "key": "y",
                "label": "Earlier",
                "kind": "estimate",
                "fields": {"point": "y"},
                "source": {"run_id": original.id, "file": "m.csv", "rows": [1]},
            }
        ],
    }
    subsequent = run(f"open('outputs/reuse.science.json','w').write({json.dumps(mapping)!r})")
    x = code_results.read_results(*scope, subsequent.id, "reuse.science.json").items[0]
    assert x.source.run_id == original.id and x.values["point"] == "3"


def test_pointer_and_indices_cannot_be_reinterpreted():
    for bad in ("/01", "/+1", "/-1", "/0/~3"):
        with pytest.raises((NotFoundError, InvalidInputError)):
            code_results.at_pointer([{"a": 1}, 2], bad)
    with pytest.raises(InvalidInputError):
        code_results.select_bytes(b"a\n2\n3\n", "v.csv", row_indices=[1, 1])


def test_standard_and_unregistered_estimators_share_originals_and_navigation(analysis):
    scope, run, read, client, _ = analysis
    first = run(r"""
import numpy as np
from statsmodels.regression.linear_model import OLS
from research_methods.results import save_results
x=np.tile([0,1,2],3)
y=np.array([2,3,4, 3,4,5, 0,3,6])
fit=OLS(y,np.column_stack((np.ones_like(x),x))).fit()
np.savetxt("outputs/languages.csv",np.column_stack([np.repeat([1,2,3],3),x,y]),
           fmt="%d",header="group,x,y",delimiter=",",comments="")
np.savetxt("outputs/result.csv",[[fit.params[1],*fit.conf_int()[1]]],
           header="increment,lo,hi",comments="",delimiter=",")
save_results("outputs/study.science.json",title="Slopes",items=[dict(
    key="slope",label="Change per unit",kind="estimate",source=dict(file="result.csv",rows=[0]),
    fields=dict(point="increment",lower="lo",upper="hi"),method="OLS",
    relations=[dict(role="members",source=dict(file="languages.csv",rows=list(range(9))))])])
""")
    ols = read(first.id, result_keys=["slope"])["results"]["items"][0]
    assert float(ols["values"]["point"]) == pytest.approx(5 / 3)
    second = run(
        r"""
import csv,json,statistics
data = list(csv.DictReader(open("files/related_0")))
increments = []
for group in sorted(set(x["group"] for x in data)):
    s = sorted((int(x["x"]),int(x["y"])) for x in data if x["group"]==group)
    increments.append((s[-1][1]-s[0][1])/(s[-1][0]-s[0][0]))
center = statistics.median(increments)
json.dump(dict(increments=increments,result=dict(value=center)),open("outputs/profile.json","w"))
json.dump(dict(title="Slopes by group", items=[dict(
   key="slope",label="Typical group endpoint slope",kind="estimate",
   method="Median of group endpoint changes per unit",interval_status="not_requested",
   source=dict(file="profile.json",pointer="/result"),fields=dict(point="value"),
   relations=[dict(role="contributions",source=dict(file="profile.json",pointer="/increments"))],
   diagnostics=[dict(affects="membership",message="One slope per group, irrespective of size.")])]),
   open("outputs/study.science.json","w"))
""",
        files=[ols["relations"][0]["mount"]],
    )
    result = read(
        second.id,
        result_keys=["slope"],
        compare_with=dict(run_id=first.id, name="study.science.json"),
    )
    item = result["results"]["items"][0]
    assert item["values"]["point"] == 1
    assert "method" in result["comparison"]["shared"][0]["definitions_changed"]
    from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
    from grammosaic.research.cited_objects import cited_objects
    from grammosaic.research.evidence_readings import resolve

    receipt = {
        "tool": "code.artifact",
        "data": {"value": result},
        "status": "ok",
        "result_ref": "compare",
    }
    from grammosaic.research.quantity_readings import cited_quantities

    (reading,) = cited_quantities("p", receipt, "/data/value/results/items/0/values/point")
    assert reading.values == {"point": 1}
    assert reading.semantics["method"] == "Median of group endpoint changes per unit"
    assert reading.context["original"]["pointer"] == "/result"
    assert "basis" not in reading.context
    handles = EvidenceHandles()
    handles.register(receipt)
    ref = handles.decode("E1.change1")
    assert resolve({"compare": receipt}, ref) == result["comparison"]["shared"][0]
    at = ref.partition("#")[2]
    targets = cited_objects(receipt, at)
    assert [(t.id, t.artifact_name, t.pointer) for t in targets] == [
        (run_id, "study.science.json", "/items/0") for run_id in (first.id, second.id)
    ]
    assert cited_objects(receipt, at + "/definitions_changed/method/before") == targets[:1]
    assert cited_objects(receipt, at + "/definitions_changed/method/after") == targets[1:]
    assert read(second.id, "profile.json", pointer="/increments")["part"] == [1, 1, 3]
    trace = evidence_trace.read_trace(*scope, RecordTarget(**item["record_target"]))
    assert trace.inputs[0].target.pointer == "/result"
    api = f"/api/researches/{second.research_id}/code-runs/{second.id}/results/study.science.json"
    assert client.get(api).json()["items"][0]["values"]["point"] == 1


def test_one_saved_candidate_is_readable_and_other_tasks_remain_separate(analysis):
    from grammosaic.research.code_views import read_view

    scope, run, read, _, _ = analysis
    a = run(r"""
from dataclasses import replace
from research_methods.evaluation import PredictionTask,Scores,compare_scores
from grammosaic.research.prediction_views import write_score_comparison
t=PredictionTask("形式","每门语言的二值观察","language","leave_one_out","有记录的语言")
def scores(v,k):
    return Scores.from_loo(dict(pareto_k_threshold=.7,pointwise=[
        dict(observation_key="B",y=1,elpd_loo=v,pareto_k=k),
        dict(observation_key="A",y=0,elpd_loo=-1,pareto_k=.3)]),task=t)
base=scores(-.8,.81)
other=scores(-.6,.1)
alternative=replace(other,task=replace(t,outcome="类别数"))
delta=compare_scores(base,{"单一候选":other,"其他目标":alternative})
write_score_comparison(delta,baseline="基线",title="预测比较",prefix="study")
""")
    view = read_view(*scope, a.id, "study.view.json")
    assert view.chart.measure.reference == "基线"
    assert view.interval_guide.interval == "正负一个标准误"
    assert view.interval_guide.equality == 0
    assert view.primary and len(view.selections) == 1
    assert view.selections[0].sources[1].row_indices == [0, 1]
    assert view.selections[0].sources[1].sample_members
    first, other = read(a.id, result_keys=["单一候选", "其他目标"])["results"]["items"]
    assert float(first["values"]["point"]) == pytest.approx(0.2)
    assert "基线" in first["diagnostics"][0]["message"]
    assert first["diagnostics"][0]["evidence"]["read"]["arguments"]["row_indices"] == [0]
    assert "point" not in other["values"]
    assert "结果定义" in other["scope"]


def test_complete_sampling_trials_and_points_reach_the_actual_unit_records(analysis):
    from grammosaic.research.code_views import read_view

    scope, execute, read, *_ = analysis
    run = execute("""
from research_methods.sampling import stratified_draws
from grammosaic.research.sample_views import write_draws, write_trials
frame=[dict(language=n,glottocode=n,region=g,y=y) for n,g,y in
       [('x','west',1),('y','west',0),('z','north',1)]]
design=stratified_draws(frame,unit='language',strata=['region'],quota=1,repeats=7,seed=1,
    estimate=lambda ids:sum(frame[i]['y'] for i in ids)/len(ids) if 0 in ids else "missing anchor")
write_draws(frame,{'每区一门':design},quantity='占比',targets={'每区一门':'两个地区等权'},prefix='study')
write_trials(frame,[
    dict(group='移除一组',label='移除西部',rows=[0,1],estimate=.2),
    dict(group='移除一组',label='移除北部',rows=[2],estimate=-.1),
    dict(group='移除两组',label='两组同时移除',rows=[0,1,2],estimate=None,reason='没有余下记录'),
], title='逐组检验',quantity='比例差',member_unit='语言',member_role='移除的语言',scope='两区')
""")
    (first,) = read(run.id, result_keys=["每区一门"])["results"]["items"]
    assert first["values"]["mandatory_in_proposal"] == 1
    assert first["values"]["not_estimable"] > 0
    assert first["diagnostics"] and first["references"]
    view = read_view(*scope, run.id, "checks.view.json")
    assert len(view.selections) == 2
    point = view.selections[0]
    assert point.label == "移除西部"
    assert point.sources[-1].sample_members
    assert point.sources[-1].member_group == "移除的语言"
    assert point.sources[-1].artifact_name == "checks.members.csv"
    assert point.sources[-1].row_indices == [0, 1]
    (failed,) = read(run.id, "checks.science.json", result_keys=["移除两组"])["results"]["items"]
    assert str(failed["values"]["estimated"]) == "0"
    assert failed["diagnostics"][0]["evidence"]["read"]["arguments"]["row_indices"] == [2]


def test_reopen_the_original_draw_without_treating_an_unresolved_check_as_absent(analysis):
    _, execute, read, *_ = analysis
    plan = execute("""
from research_methods.sampling import draw_units
from grammosaic.research.sample_views import write_review_draw
rows = [dict(unit=f"{i:03d}", area=str(i//4)) for i in range(8)]
draw = draw_units(rows, unit="unit", strata=["area"], quota=2, repeats=1, seed=17)
write_review_draw(rows, draw, target="Uncoded entries", purpose="Check the cited examples")
""")
    assert read(plan.id, "review.json", pointer="/summary/accepted")["part"] == 1
    followup = execute("""
import csv, json
from research_methods.diagnostics import recording_profile
rows = list(csv.DictReader(open("files/review.csv")))
assert len(rows)==8 and all(len(r["unit"])==3 and r["inclusion"]=="0.5" for r in rows)
chosen = [r["unit"] for r in reversed(rows) if r["selected"]=="1"]
assert len(chosen)==4
# Two positive findings, one explicit negative, one inaccessible grammar.
known = recording_profile(
    [r["unit"] for r in rows], [], present=chosen[:2], absent=chosen[2:3]
)
json.dump(known, open("outputs/after.json","w"))
""", files=[dict(
        kind="artifact", name="review.csv", run_id=plan.id, artifact_name="review.units.csv",
    )])
    assert read(followup.id, "after.json", pointer="/frame/event_counts")["part"] == [2, 7]
    assert read(followup.id, "after.json", pointer="/coverage")["part"] == 0
    assert read(followup.id, "after.json", pointer="/frame/unresolved")["part"] == 5
    assert read(plan.id, "review.json", pointer="/design/seed")["part"] == 17


def test_frame_writers_agree_on_original_row_positions_and_missing_values(tmp_path):
    import csv

    import pandas as pd
    from research_methods.identification import Unknown, configurations
    from research_methods.sampling import stratified_draws
    from research_methods.verification import Check, Verification

    from grammosaic.research.identification_views import write_ranges
    from grammosaic.research.sample_views import write_draws, write_trials
    from grammosaic.research.verification_views import write_checks

    frame = pd.DataFrame(
        {"language": ["甲", "乙", "丙"], "code": pd.array([1, None, 0], dtype="Int64")},
        index=[7, 2, 7],
    )
    domain = configurations(
        [Unknown("b", "missing", [0, 1], [1])],
        lambda d: (1 + d["b"]) / 3,
        target="占比",
        assumptions="原样本每种语言一次",
    )
    write_ranges(frame, {"全体": domain}, title="可能范围", unit="占比", directory=tmp_path)
    write_checks(
        frame,
        Verification(domain),
        {"核查": (Check("second", ("b",)),)},
        title="核查方案",
        unit="占比",
        cost_unit="小时",
        directory=tmp_path,
        prefix="verify",
    )
    study = stratified_draws(
        frame, unit="language", quota=1, repeats=5, seed=17, estimate=lambda ids: ids[0]
    )
    write_draws(
        frame,
        {"一次一种": study},
        quantity="原位置",
        targets={"一次一种": "全部语言"},
        directory=tmp_path,
    )
    write_trials(
        frame,
        [{"group": "移除", "label": "乙", "rows": [1], "estimate": 0.5}],
        title="移除核对",
        quantity="占比",
        member_unit="语言",
        member_role="移除的语言",
        scope="原样本",
        directory=tmp_path,
    )
    for prefix in ("range", "verify", "sampling", "checks"):
        with (tmp_path / f"{prefix}.members.csv").open(encoding="utf-8", newline="") as f:
            assert list(csv.reader(f)) == [
                ["language", "code"],
                ["甲", "1"],
                ["乙", ""],
                ["丙", "0"],
            ]


def test_ranges_keep_assumptions_examples_and_original_gaps_distinct_from_inference(analysis):
    from grammosaic.app.report_science import reading_text

    scope, run, read, _, _ = analysis
    result = run(r"""
from research_methods.identification import Unknown, configurations, unresolved
from grammosaic.research.identification_views import write_ranges
gaps=[Unknown("language","missing",[0,1],[1,2],"One shared value")]
goal=dict(target="Proportion",assumptions="Each language once.")
def p(d):return (d["language"]+1)/2
write_ranges([dict(lang="a",value=1),dict(lang="b",value=None),dict(lang="b",value=None)],{
 "all":configurations(gaps,p,**goal),
 "seen":configurations(gaps,p,draws=2,seed=1,**goal),
 "half":configurations(gaps,lambda d: 1 if d["language"] else "zero mass",**goal),
 "none":unresolved(**goal,needs=["Eligible frame size"]),
},title="Value range",unit="proportion")
""")
    science = "range.science.json"
    reading = code_results.read_results(*scope, result.id, science)
    assert not reading.unreadable
    bounded, sampled, conditional, missing = reading.items
    assert not bounded.restricted and sampled.restricted and conditional.restricted
    assert all(item.interval_status is None and item.point_status is None for item in reading.items)
    assert bounded.values["range_lower"] == 0.5 and bounded.values["range_upper"] == 1
    assert "可行下界 0.5" in reading_text(bounded)
    assert "试算最小值" in reading_text(sampled)
    assert "可行上界" not in reading_text(sampled)
    assert (
        conditional.values["range_conditional_lower"] == 1 and conditional.values["undefined"] == 1
    )
    assert "Eligible frame size" in missing.diagnostics[0].message
    assert next(r for r in bounded.relations if r.role == "uncertain").row_indices == [1, 2]
    item = read(result.id, science, result_keys=[bounded.key])["results"]["items"][0]
    assert item["values"]["range_status"] == "可行范围"
    assert item["scope"] == "Each language once."
    assert item["references"] and "置信水平" in item["diagnostics"][0]["message"]
    assert item["record_target"]["pointer"] == "/items/0"
    domain = next(r for r in bounded.relations if r.role == "domains")
    table, _ = code.read_artifact(*scope, result.id, domain.artifact_name)
    import csv

    with table.open() as f:
        witness = next(csv.DictReader(f))
    assert (witness["minimum"], witness["maximum"]) == ("0", "1")
    assert json.loads(witness["member_rows"]) == [1, 2]


def test_society_missingness_separates_observations_scenarios_and_unsupported(analysis):
    from grammosaic.app.report_science import reading_text
    from grammosaic.research.completion_views import society_frame

    with pytest.raises(ValueError, match="society"):
        society_frame(dict(unit="original_language_record", population="eligible"), kind="numeric")
    scope, run, read, _, _ = analysis
    result = run(r"""
from research_methods.completion import Population
from research_methods.completion_analysis import analyze, attainable
from grammosaic.research.completion_views import write_completions
p=Population.from_rows([dict(unit_id=str(i),target=v) for i,v in enumerate((0,0,1,1,None))],
    kind="binary",levels=[0,1])
def a(s):return analyze(s,event=1,estimand="Society share")
base=a(p.complete_case())
scenario=a(p.completions([{"4":0},{"4":1}],details={"assumption":"sensitivity"}))
blocked=a(p.completions([],unsupported={"4":"missing_group"},details={}))
write_completions({"base":base,"scenario":scenario,"blocked":blocked},
    bounds={"range":attainable(base,assumptions="any binary value")},
    title="Societies",unit="proportion")
""")
    name = "completion.science.json"
    receipt = code_results.read_results(*scope, result.id, name)
    assert not receipt.unreadable
    base, scenario, blocked, bound = receipt.items
    assert base.values["observed"] == 4 and base.values["denominator"] == 4
    assert scenario.values["point"] == pytest.approx(0.5)
    assert "补全份数 2" in reading_text(scenario)
    assert next(r for r in scenario.relations if r.role == "imputations").artifact_name.endswith(
        ".csv"
    )
    assert next(r for r in blocked.relations if r.role == "unsupported").row_indices == [4]
    assert blocked.point_status == "not_estimable" and not any(
        r.role == "members" for r in blocked.relations
    )
    assert (bound.values["range_lower"], bound.values["range_upper"]) == (0.4, 0.6)
    assert (
        read(result.id, name, result_keys=["scenario"])["results"]["items"][0]["values"]["missing"]
        == 1
    )


def test_crossed_sampling_reports_both_margins_and_a_missing_interval_without_an_iid_fallback(
    analysis,
):
    scope, run, *_ = analysis
    result = run(r"""
from research_methods.completion import Population
from research_methods.completion_analysis import analyze
from grammosaic.research.completion_views import write_completions
rows = [dict(unit_id=str(i), target=i//2, society=i, constant=1) for i in range(4)]
plan=Population.from_rows(rows, kind="binary",levels=[0,1]).complete_case()
links=[dict(member_id=f"{i}-{j}", unit_id=str(i), society=i, language=j, constant=1)
       for i in range(4) for j in range(2)]
def measured(group):
    return analyze(plan, estimand="记录中符合条件的比例", event=1, members=links, cluster=group)
write_completions({"配对":measured(("language","society")),
                   "单一组":measured(("constant","society"))},title="分组依据",unit="proportion")
""")
    checked = code_results.read_results(*scope, result.id, "completion.science.json")
    assert not checked.unreadable
    joint, single = checked.items
    assert joint.values["point"] == single.values["point"] == 0.5
    assert "cluster_count" not in joint.values and joint.values["first_clusters"] == 2
    assert joint.values["second_clusters"] == 4 and joint.values["cluster_cells"] == 8
    assert "同一语言和同一社会" in joint.interval_method
    assert any("10.1198/jbes" in item.url for item in joint.references)
    assert single.values["first_clusters"] == 1 and "lower" not in single.values
    assert any("只剩一组" in d.message for d in single.diagnostics)


def test_completion_evidence_distinguishes_recorded_from_simulated_and_restricted(tmp_path):
    from research_methods.completion import Population
    from research_methods.completion_analysis import analyze

    from grammosaic.research.completion_views import write_completions

    p = Population.from_rows(
        [
            dict(
                unit_id=str(i),
                target=v,
                area=i // 2,
                status="observed" if v is not None else "missing",
            )
            for i, v in enumerate([1, 0, 1, None, 0, None])
        ]
        + [dict(unit_id="x", status="inapplicable")],
        kind="binary",
        levels=[0, 1],
    )
    options = dict(estimand="society share", event=1, cluster="area")
    base = analyze(p.complete_case(), **options)
    weighted = analyze(p.weighted(by=["area"]), **options)
    mi = analyze(p.completions([{"3": 1, "5": 1}, {"3": 0, "5": 1}], details={}), **options)
    write_completions(
        {"obs": base, "ipw": weighted, "mi": mi},
        title="compare",
        unit="proportion",
        directory=tmp_path,
    )
    obs, ipw, simulated = json.loads((tmp_path / "completion.summary.json").read_text())
    assert obs["denominator"] == 4 and obs["observed_events"] == 2
    assert ipw["observed_weight_sum"] == 6 and ipw["unit_count"] == 4
    assert simulated["observed_events"] == 2 and simulated["imputed_events"] == 1.5
    assert simulated["eligible"] == 6 and simulated["excluded"] == 1
    assert (
        simulated["cluster_count"] == 3 and simulated["within_sets"] == 1
    )  # One draw has identical cluster means.
    assert simulated["analysis_scale"]["status"] == "point_only" and "lower" not in simulated
    reordered = analyze(
        p.complete_case(),
        **options,
        members=[dict(r, description="extra") for r in reversed(base.members)],
    )
    write_completions(
        {"left": base, "right": reordered},
        directory=tmp_path,
        unit="proportion",
        title="same target",
        prefix="ordered",
    )
    opposite = analyze(p.complete_case(), event=0, estimand=base.estimand)
    with pytest.raises(ValueError, match="coding"):
        write_completions(
            {"a": base, "b": opposite}, directory=tmp_path, unit="proportion", title="mix"
        )


def test_source_check_records_readings_and_conditional_answers_separately(analysis):
    scope, run, read, _, _ = analysis
    result = run(r"""
from research_methods.identification import Unknown, configurations
from research_methods.verification import Check, Finding, Verification
from grammosaic.research.verification_views import write_checks
domain = configurations([Unknown(k, 'missing', [0,1], [i]) for i,k in enumerate('ab')],
    lambda d: 2*d['a'] + d['b'] - .5, target="contrast", assumptions="all four combinations")
v=Verification(domain).revise(Finding('book p.3', 'adopted', 'a confirmed', {'a':0}))
v=v.revise(Finding('catalog','unavailable','b not documented',check='second'))
write_checks([dict(id='a'),dict(id='b')],v,{'check':(Check('first',('a',)),Check('second',('b',)))},
             title='compare',unit='points',cost_unit='hours')
""")
    record = code_results.read_results(*scope, result.id, "checks.science.json")
    assert not record.unreadable
    (item,) = record.items
    assert (item.values["gain"], item.values["additional"], item.values["fixed"]) == (1, 0, 1)
    assert item.values["answers"] == item.values["newly_decisive"] == 2
    assert next(r for r in item.relations if r.role == "uncertain").row_indices == [0, 1]
    assert (
        read(result.id, "checks.science.json", result_keys=["check"])["results"]["items"][0][
            "values"
        ]["cost"]
        == 2
    )


def test_group_bounds_expose_actual_sides_and_uncertain_members(analysis):
    scope, run, _, _, _ = analysis
    out = run(r"""
from research_methods.completion import Population
from research_methods.identification import ratio_difference
from grammosaic.research.identification_views import write_ranges
from grammosaic.research.verification_views import write_checks
from research_methods.verification import Verification,Check
rows=[dict(unit_id=k,target=v) for k,v in zip("abcde",[1,None,2,0,None])]
p=Population.from_rows(rows,kind="categorical",levels=(0,1,2))
opts=dict(event=[1],inapplicable=[2],missing_applicability='unknown',assumptions="Fixed groups.")
A=p.event_bounds(**opts,target="Reference",members=["a","b","c"])
B=p.event_bounds(**opts,target="Comparison",members=["d","e"])
d=ratio_difference(reference=A,comparison=B,target="Difference",assumptions="Independent options.")
write_ranges(rows,{"delta":d},title="范围",unit="比例差")
write_checks(rows,Verification(d),{"first":(Check("check",("b",)),)},title="补证",unit="比例差",cost_unit="份")
""")
    reading = code_results.read_results(*scope, out.id, "range.science.json")
    assert not reading.unreadable
    (item,) = reading.items
    assert item.values["range_lower"] == -1 and item.values["range_upper"] == 0
    sources = {r.role: r for r in item.relations}
    assert sources["reference_inapplicable"].row_indices == [2]
    assert sources["comparison_eligibility"].row_indices == [4]
    assert sources["reference_event"].row_indices == [0]
    ref = sources["components"]
    data, _ = code.read_artifact(*scope, out.id, ref.artifact_name)
    import csv

    with data.open() as handle:
        arms = {
            (r["extreme"], r["arm"]): (int(r["numerator"]), int(r["denominator"]))
            for r in csv.DictReader(handle)
        }
    # Either 1/1 or 2/2 realizes the same upper bound on the reference proportion.
    assert arms["minimum", "reference"] in {(1, 1), (2, 2)}
    assert arms["minimum", "comparison"] in {(0, 1), (0, 2)}
    assert arms["maximum", "reference"] == arms["maximum", "comparison"] == (1, 2)
    checks = code_results.read_results(*scope, out.id, "checks.science.json")
    assert not checks.unreadable
    assert checks.items[0].values["answers"] == 3


def test_original_coding_and_variable_denominators_in_readable_completions(tmp_path):
    import json

    from research_methods.completion import Population
    from research_methods.completion_analysis import analyze

    from grammosaic.research.completion_views import write_completions

    f = Population.from_rows(
        [dict(unit_id=k, target=v) for k, v in zip("abcde", [0, 1, 2, 3, None], strict=True)],
        kind="categorical",
        levels=(0, 1, 2, 3),
    )
    args = dict(estimand="grouped event", event=[2, 3], inapplicable=[0])
    obs = analyze(f.complete_case(), **args)
    simulation = f.completions([dict(e=0), dict(e=2)], details={})
    trial = analyze(simulation, **dict(args, event=[3, 2]))
    write_completions(
        {"observed": obs, "test": trial}, title="传承", unit="比例", directory=tmp_path
    )
    raw, s = json.loads((tmp_path / "completion.summary.json").read_text())
    assert (raw["numerator"], raw["denominator"]) == (2, 3)
    assert s["observed_events"] == 2 and s["imputed_events"] == 0.5
    assert s["known_inapplicable"] == 1
    assert (s["minimum_applicable"], s["maximum_applicable"]) == (3, 4)
    counts = json.loads((tmp_path / "completion-2.estimates.json").read_text())
    assert [r["counts"][0]["denominator"] for r in counts] == [3, 4]
    assert [r["inapplicable_keys"] for r in counts] == [["a", "e"], ["a"]]
    assert s["point"] == pytest.approx((2 / 3 + 3 / 4) / 2)
    with pytest.raises(ValueError, match="coding"):
        write_completions(
            {"observed": obs, "other": analyze(simulation, **dict(args, inapplicable=[]))},
            title="错误比较",
            unit="比例",
            directory=tmp_path,
        )
