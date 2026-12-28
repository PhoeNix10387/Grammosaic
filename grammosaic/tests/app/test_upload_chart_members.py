"""A chart names logical records in a verified original, not IDs or lines on screen."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.assistant.workflows.code_feedback import (
    _chart_source,
    chart_selection_reading,
    selection_bindings,
    trace_selection,
)
from grammosaic.assistant.workflows.object_facts import large_code_position
from grammosaic.errors import ConflictError
from grammosaic.research.code_views import SaveChart, read_view, read_visual_selection, save_chart
from grammosaic.research.evidence_parts import ChartMemberFocus
from grammosaic.research.member_changes import compare_members
from tests.fixtures.inquiry import ok
from tests.fixtures.record_links import run, trace, upload
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create


def test_derived_members_survive_remount_and_keep_roles_separate(clients):
    client, _, _ = clients
    rid = create(client)["id"]
    root = f"/api/researches/{rid}"
    ctx = client.app.state.research, ok(client.get("/api/auth/me"))["id"], rid
    # The subtotal shares an identifier with two individual records and is not a member.
    rows = 'id\tform\nA\t"a\nb"\nC\t?\nA\td\nB\tc\nA\t小计 2\n'
    source = upload(client, root, rows.encode("utf-16"))
    other = upload(client, root, b"id\tform\nA\tother\n")
    original = dict(file_id=source["id"], sha256=source["sha256"], filename=source["filename"])
    roles = {"yes": "numerator", "all": "denominator", "out": "excluded"}
    result = run(
        client, root, [dict(kind="upload", name="raw", file_id=source["id"])],
        r"""open("outputs/group.csv","w").write(
    'g,pct,yes,all,out\nX,66.7,"[2,0,2]","[3,2,0]",[1]\nY,0,[],[3],[]\n')
""",
        *[dict(name="raw", output="group.csv", source_rows_column=col) for col in roles],
    )
    assert _chart_source(result, ["group.csv"])["linked_records"] == {
        "group.csv": dict.fromkeys(roles, "raw"),
    }
    chart = dict(kind="bar", source=dict(artifact_name="group.csv"), x="g", y="pct")

    def save(**options):
        saved = save_chart(*ctx, result["id"], SaveChart(
            operation_id=uuid4().hex, title="异形比例", chart={**chart, **options},
        ))
        return *ctx, result["id"], saved.name

    plain = read_visual_selection(*save(), ["row:0"])
    receipt = chart_selection_reading(plain.model_dump(mode="json"), "E1#/data/value")
    item, = receipt["items"]
    assert "member_tables" not in item and "member_evidence" in item
    assert all(link["upload"] == original for link in item["record_inputs"])
    assert item["record_inputs"][0]["read"]["arguments"]["target"]["kind"] == "upload"
    args = save(member_links=[
        dict(source_rows_column=col, member_role=role, member_unit="语形", language_key_column="id")
        for col, role in roles.items()
    ])
    view = read_view(*args)
    assert view.empty_members["row:1"][0].member_role == "numerator"
    assert "upload" not in str(view.original_manifest())
    picked = read_visual_selection(*args, ["row:0"])
    both = read_visual_selection(*args, ["row:0", "row:1"])
    assert [m.sources[-1].selection.row_indices for m in both.items] == [[1], [3]]
    mark, = picked.items
    plot, yes, all_rows, out = mark.sources
    assert not plot.sample_members
    assert yes.selection.row_indices == [2, 0]
    assert yes.selection.rows == [["A", "d"], ["A", "a\nb"]]
    assert all_rows.selection.row_indices == [3, 2, 0] and out.selection.row_indices == [1]
    focus = dict(upload=original, role="numerator", row_indices=[2, 0], reference_rows=[3, 2, 0])
    picked.verify_focus(ChartMemberFocus(**focus))
    for changed in (dict(file_id=other["id"]), dict(sha256=other["sha256"])):
        with pytest.raises(ConflictError):
            picked.verify_focus(ChartMemberFocus(**{**focus, "upload": {**original, **changed}}))
    target = dict(kind="code", id=result["id"], artifact_name=args[-1],
                  selection_ids=["row:0"], member_focus=focus)
    addresses = [link["target"] for link in trace(client, root, target)["inputs"]]
    expected = dict(kind="upload", id=source["id"], version=source["sha256"])
    positions = [a["row_indices"] for a in addresses if a["kind"] == "upload"]
    assert [2, 0] in positions and [3, 2, 0] in positions and [1] in positions, addresses
    assert all(expected.items() <= a.items() for a in addresses if a["kind"] == "upload")
    # A revised comparison of two marks can follow the original positions even
    # though no member array is stored in the authored chart.
    def comparison(index, count):
        cell = SimpleNamespace(run_id=result["id"], artifact_name="group.csv", row_index=index)
        group = SimpleNamespace(denominator=[cell], numerator=[cell], denominator_count=count,
                                label="分母")
        return SimpleNamespace(focal=group, reference=None)

    figure = SimpleNamespace(run_id=result["id"], artifact_name=args[-1])
    delta = compare_members(*ctx, comparison(0, 3), comparison(1, 1), figure, figure)
    assert [(change.row.number, change.entered) for change in delta] == [(2, False), (4, False)]
    selection = picked.model_dump(mode="json")
    binding = chart_selection_reading(selection, "E2#/data/value", member_focus=focus)
    address = binding["focus"]["read"]["arguments"]["target"]
    assert {**expected, "row_indices": [2, 0]}.items() <= address.items()
    assert binding["focus"]["denominator"]["records"] == 3
    assert binding["items"][0]["member_tables"][0]["distinct_language_keys"] == 2
    mount = chart_selection_reading(
        both.model_dump(mode="json"), "E2#/data/value", run_id=result["id"], artifact_name=args[-1],
    )["member_input"]
    run(client, root, [mount], """import json
data=json.load(open('files/members.json'))
t,=data['tables']
e,=data['excluded_tables']
assert t['upload']==e['upload'] and t['upload']['filename']=='observations.tsv'
assert [r['row_index'] for r in t['rows']]==[0,2,3] and e['rows'][0]['row_index']==1
assert {m['member_role'] for m in t['rows'][0]['memberships']}=={'numerator','denominator'}
assert {m['mark_id'] for m in t['rows'][2]['memberships']}=={'row:0','row:1'}
assert all(r['values'][1]!='小计 2' for r in t['rows']+e['rows'])
""", dict(name=mount["name"], output="stdout"))


def test_large_upload_focus_does_not_mount_an_entire_file_as_a_subset():
    group = dict(upload=dict(file_id="file", filename="data.csv", sha256="a"*64),
                 role="numerator", row_indices=list(range(200)), reference_rows=list(range(320)))
    chart = chart_selection_reading({"items": []}, member_focus=group)
    reading = selection_bindings({"selected_marks": chart}, {"member_focus": group}, "R#/request")
    focus = reading["selected_marks"]["focus"]
    assert "member_input" not in chart and "read" not in focus
    for key, controls in [("row_indices", focus), ("reference_rows", focus["denominator"])]:
        assert controls["complete_file"]["file_id"] == "file"
        assert controls["positions_for_code"]["reference"] == "R#/request/member_focus/" + key
    target = dict(kind="code", id="chart", artifact_name="a.view.json", selection_ids=["row:0"],
                  member_focus=group)
    assert large_code_position(target)["source"] == {"upload": group["upload"]}
    raw = dict(kind="upload", id="file", version="a"*64, row_indices=group["row_indices"])
    trace_data = {"target": target, "original": {}, "inputs": [{"target": raw}]}
    receipt = {"data": {"evidence": trace_data}, "result_ref": "R"}
    evidence = trace_selection(receipt)["data"]["evidence"]
    assert evidence["inputs"][0]["position"]["records"] == 200
    assert "row_indices" not in evidence["inputs"][0]["position"]
    assert receipt["data"]["evidence"]["inputs"][0]["target"] == raw
