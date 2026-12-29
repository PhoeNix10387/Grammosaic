"""A real uploaded original, its remount and individual cells have a common address."""

from uuid import uuid4

import pytest
from sqlalchemy import select

from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.cited_objects import cited_objects, original_reader
from grammosaic.storage.workspace import CodeRecordLinks, CodeRunRow
from tests.fixtures.inquiry import ok
from tests.fixtures.record_links import choices, run, trace, upload
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create


def test_same_run_detail_link_requires_row_mapping_only_for_the_named_output():
    from grammosaic.errors import InvalidInputError
    from grammosaic.research.code import CodeScienceChoices
    from grammosaic.research.code_basis import validate_inputs

    valid = dict(name="outputs/detail.csv", output="rates.csv", source_rows_column="rows")
    unknown = dict(name="outputs/detail.csv", output="changes.csv")
    with pytest.raises(InvalidInputError, match=r"detail\.csv.*changes\.csv.*source_rows_column"):
        validate_inputs(CodeScienceChoices(**choices(valid, unknown)), [])
    validate_inputs(CodeScienceChoices(**choices(valid)), [])


def mapped(client, root):
    original = upload(client, root, 'id\tform\nA\t"a\nb"\n\nB\tc\nA\td\n'.encode("utf-16"))
    source = dict(kind="upload", id=original["id"], version=original["sha256"])
    result = run(
        client,
        root,
        [dict(name="raw", kind="upload", file_id=source["id"])],
        """import csv,json
with open('files/raw',encoding='utf-16',newline='') as stream:
    source=csv.reader(stream,delimiter='\\t')
    next(source)
    rows={}
    for i,row in enumerate(source):
        if row:
            rows.setdefault(row[0],[]).append(i)
with open('outputs/count.csv','w') as output:
    write=csv.writer(output).writerow
    write(['group','n','records'])
    for group, positions in rows.items():
        write([group,len(positions),json.dumps(positions)])
open('outputs/other.csv','w').write('value\\n1\\n')
open('outputs/mistake.csv','w').write('index\\n99\\n')
""",
        dict(name="raw", output="count.csv", source_rows_column="records"),
        dict(name="raw", output="other.csv", row_indices=[2]),
        dict(name="raw", output="mistake.csv", source_rows_column="index"),
    )
    return source, result


def test_aggregate_reads_frozen_input_rows_across_pages_aliases_and_same_named_uploads(clients):
    a, b, config = clients
    rid = create(a)["id"]
    owner = ok(a.get("/api/auth/me"))["id"]
    root = f"/api/researches/{rid}"
    source, result = mapped(a, root)
    run_id = result["id"]
    item = dict(kind="code", id=run_id, artifact_name="count.csv")
    other = upload(a, root, b"id\tform\nA\tchanged")
    host = ResearchTools(a.app.state.research, config)
    ctx = host.begin(owner, rid)
    preview = host.call(ctx, "research.files", {"file_id": source["id"], "offset": 2})
    (located,) = cited_objects(preview.model_dump(mode="json"), "/data/value/rows/1/1")
    assert located.model_dump(exclude_none=True) == {**source, "row_indices": [3], "column": "form"}
    assert trace(a, root, located.model_dump())["original"]["table"]["rows"] == [["A", "d"]]
    selected = {**item, "row_indices": [0]}
    res = host.call(
        ctx, "code.artifact", {"run_id": run_id, "name": "count.csv", "row_indices": [0]}
    )
    lookup = compact(res.model_dump(mode="json"))["data"]["value"]["basis_read"]
    assert lookup["arguments"]["target"] == selected
    for key in ("selected_file", "complete_file", "basis_read"):
        reopened = host.call(ctx, "evidence.result", {
            "result_ref": res.result_ref + "#/data/value/" + key
        })
        assert reopened.status == "ok" and reopened.data["value"] == res.data["value"][key]
    assert res.data["value"]["selected_file"]["row_indices"] == [0]
    assert "row_indices" not in res.data["value"]["complete_file"]
    saved = host.call(ctx, lookup["tool"], lookup["arguments"])
    assert saved.status == "ok", saved
    reading = saved.data["evidence"]
    assert reading["original"]["choices"]["rationale"] == choices()["rationale"]
    (link,) = reading["inputs"]
    assert link["role"] == "declared"
    assert {k: v for k, v in link["target"].items() if v is not None} == {
        **source, "row_indices": [0, 3]
    }
    reader = original_reader(link["target"])
    reread = host.call(ctx, reader["tool"], reader["arguments"])
    table = reread.data["evidence"]["original"]["table"]
    assert table == {
        "columns": ["id", "form"],
        "rows": [["A", "a\nb"], ["A", "d"]],
        "row_indices": [0, 3],
    }
    assert (
        trace(a, root, {**source, "row_indices": [3, 0]})["original"]["table"]["rows"]
        == table["rows"][::-1]
    )
    uses = trace(a, root, {**source, "row_indices": [3]})["uses"]
    assert any(e["target"].get("row_indices") == [0] and e["role"] == "declared" for e in uses)
    assert not any(e["target"].get("artifact_name") == "other.csv" for e in uses)
    assert not trace(a, root, dict(kind="upload", id=other["id"]))["uses"]
    assert (
        a.post(root + "/evidence/trace", json={**source, "version": other["sha256"]}).status_code
        == 409
    )
    assert b.post(root + "/evidence/trace", json=source).status_code == 404
    assert a.post(root + "/evidence/trace", json={**source, "row_indices": [99]}).status_code == 409
    mistake = next(f for f in result["artifacts"] if f["name"] == "mistake.csv")
    assert mistake["unresolved_row_links"] == [{"name": "raw", "source_rows_column": "index"}]
    partial = trace(a, root, {**selected, "artifact_name": "mistake.csv"})
    assert any(i["role"] == "unknown" for i in partial["inputs"])
    again = run(
        a,
        root,
        [dict(kind="run_input", name="moved.tsv", input_name="raw", run_id=run_id)],
        "print(open('files/moved.tsv',encoding='utf-16').read())",
        dict(name="moved.tsv", output="stdout", row_indices=[2]),
    )
    summary = trace(a, root, dict(kind="code", id=again["id"]))["original"]
    assert summary["has_stdout"] is True
    assert "text" not in summary and "stdout" not in summary
    assert not trace(a, root, dict(kind="code", id=run_id))["original"].get("has_stdout")
    assert "has_stdout" not in trace(a, root, item)["original"]
    target = trace(a, root, dict(kind="code", id=again["id"], pointer="/stdout"))
    assert "text" in target["original"] and "has_stdout" not in target["original"]
    assert target["original"]["text"] == again["stdout"]
    assert (
        next(i["target"] for i in target["inputs"] if i["role"] == "declared")["id"] == source["id"]
    )
    frozen = host.call(ctx, "code.read", dict(run_id=again["id"], input_file="moved.tsv"))
    assert frozen.data["value"]["original"] == source
    with a.app.state.research.database.session() as session:
        data = session.scalars(
            select(CodeRecordLinks).where(CodeRecordLinks.run_id == run_id)
        ).one()
        assert data.positions == [[0, 3], [2]]
    assert "positions" not in result


def test_mapped_output_of_selected_saved_rows_uses_their_original_positions(clients):
    a, _, _ = clients
    root = "/api/researches/" + create(a)["id"]
    first = run(a, root, [], r"open('outputs/first.csv','w').write('label\nzero\none\ntwo\n')")
    second = run(
        a,
        root,
        [
            dict(
                kind="artifact",
                name="raw",
                run_id=first["id"],
                artifact_name="first.csv",
                row_indices=[2, 0],
            )
        ],
        r"open('outputs/output.csv','w').write('record\n1\n0\n')",
        dict(name="raw", output="output.csv", source_rows_column="record"),
    )
    t = trace(
        a, root, dict(kind="code", id=second["id"], artifact_name="output.csv", row_indices=[0])
    )
    link = next(i for i in t["inputs"] if i["role"] == "declared")
    assert link["target"]["row_indices"] == [0]
    assert trace(a, root, link["target"])["original"]["table"]["rows"] == [["zero"]]


def test_summary_can_point_to_detail_rows_produced_in_the_same_calculation(clients):
    from grammosaic.research import code_basis
    from tests.fixtures.inquiry import answers, decide, save, seed

    client, _, _ = clients
    study = create(client)["id"]
    root = f"/api/researches/{study}"
    upload_file = upload(client, root, b"key\tvalue\nA\ta\nB\tb\nA\tc\n")
    result = run(
        client, root, [dict(name="raw", kind="upload", file_id=upload_file["id"])],
        """import csv
with open('files/raw') as f:
    source=list(csv.reader(f, delimiter='\\t'))[1:]
with open('outputs/detail.csv','w') as f:
    write=csv.writer(f).writerow
    write(['token','source_row'])
    for i in [2,0,1]:
        write([source[i][1],i])
open('outputs/rates.csv','w').write('group,n,members\\nA,2,"[1,0]"\\nB,1,[2]\\n')
open('outputs/unlinked.csv','w').write('members\\n0\\n')
""",
        dict(name="outputs/detail.csv", output="rates.csv", source_rows_column="members"),
        dict(name="raw", output="detail.csv", source_rows_column="source_row"),
        dict(name="outputs/missing.csv", output="unlinked.csv", source_rows_column="members"),
        dict(name="outputs/unlinked.csv", output="unlinked.csv", source_rows_column="members"),
    )
    base = dict(kind="code", id=result["id"], artifact_name="rates.csv")
    a, b = ({**base, "row_indices": [i]} for i in (0, 1))
    declared = [x for x in trace(client, root, a)["inputs"] if x["role"] == "declared"]
    (detail,) = [x["target"] for x in declared]
    assert detail["artifact_name"] == "detail.csv" and detail["row_indices"] == [1, 0]
    read = trace(client, root, detail)
    assert read["original"]["table"]["rows"] == [["a", "0"], ["c", "2"]]
    (original,) = [x["target"] for x in read["inputs"] if x["role"] == "declared"]
    assert original["id"] == upload_file["id"] and original["row_indices"] == [0, 2]
    assert any(x["target"].get("row_indices") == [0] and x["target"].get("artifact_name")
               == "rates.csv" and x["role"] == "declared" for x in read["uses"])
    assert list(code_basis.inputs_for(result, "rates.csv"))[0]["artifact_name"] == "detail.csv"
    unresolved = next(x for x in result["artifacts"] if x["name"] == "unlinked.csv")
    assert {(e["name"], e["source_rows_column"]) for e in unresolved["unresolved_row_links"]} == {
        ("outputs/unlinked.csv", "members"),
        ("outputs/missing.csv", "members"),
    }
    assert not list(code_basis.inputs_for(result, "unlinked.csv"))
    assert not [x for x in trace(client, root, {**a, "artifact_name": "unlinked.csv"})["inputs"]
                if x["role"] == "declared"]
    q = save(client, root, dict(kind="question", text="分组比例是否可靠？"))["id"]
    for key, target in (("a", a), ("b", b)):
        seed(client.app.state.research, study, key, [target])
        decide(client, root, "apply", question_id=q, record_id=key)
    decide(client, root, "correct_fact", source={**original, "row_indices": [2]})
    affected = answers(client, root, q)
    assert affected["a"]["causes"][0]["kind"] == "fact"
    assert affected["b"]["status"] != "pending"


def test_plot_uses_original_mount_positions_once_even_for_manual_marks(clients):
    from grammosaic.research.code_views import (
        SaveChart,
        read_view,
        read_visual_selection,
        save_chart,
    )

    client, _, _ = clients
    rid = create(client)["id"]
    root = f"/api/researches/{rid}"
    ctx = client.app.state.research, ok(client.get("/api/auth/me"))["id"], rid
    detail = run(
        client, root, [], r"open('outputs/detail.csv','w').write('lang\na\nb\nc\nd\n')",
    )
    summary = run(
        client, root,
        [dict(kind="artifact", name="raw", run_id=detail["id"],
              artifact_name="detail.csv", row_indices=[3, 1, 0])],
        r"""open('outputs/group.csv','w').write('g,n,used\nA,2,"[2,0,2]"\nB,1,[1]\nC,0,[]\n')""",
        dict(name="raw", output="group.csv", source_rows_column="used"),
    )
    chart = dict(kind="bar", source=dict(artifact_name="group.csv"), x="g", y="n")
    item = dict(
        id="manual", label="A", unit="组",
        sources=[dict(artifact_name="group.csv", row_indices=[0])],
    )
    spec = SaveChart(operation_id="test", title="各组记录", chart=chart, selections=[item])
    saved = save_chart(*ctx, summary["id"], spec)
    args = *ctx, summary["id"], saved.name
    view = read_view(*args)
    assert view.linked_rows["manual"][0].row_indices == [0, 3]
    assert view.linked_rows["row:2"][0].row_indices == []
    selection = read_visual_selection(*args, ["manual"])
    mark, = selection.items
    assert not any(s.sample_members for s in mark.sources)
    link, = mark.linked_rows
    assert (link.run_id, link.artifact_name, link.row_indices) == (
        detail["id"], "detail.csv", [0, 3],
    )
    target = dict(kind="code", id=summary["id"], artifact_name=saved.name)
    records = trace(client, root, {**target, "selection_ids": ["manual"]})["inputs"]
    evidence, = [i for i in records if i["label"] == "计算原记录"]
    assert trace(client, root, evidence["target"])["original"]["table"]["rows"] == [["a"], ["d"]]
    empty = trace(client, root, {**target, "selection_ids": ["row:2"]})
    # The file is still listed among the mounts available to this program.
    # An empty positional link must not promote the mount into a used record set.
    assert not any(
        i["role"] != "available" and (i.get("target") or {}).get("id") == detail["id"]
        for i in empty["inputs"]
    ), empty["inputs"]
    # The run saving a new chart may differ from the run that made its CSV.
    linked = SaveChart(operation_id="other", title="记录", chart={
        **chart, "source": {**chart["source"], "run_id": summary["id"]},
        "member_links": [dict(source_rows_column="used", member_unit="记录")],
    })
    other = save_chart(*ctx, detail["id"], linked)
    member, = read_visual_selection(*ctx, detail["id"], other.name, ["row:0"]).items
    assert member.sources[-1].selection.rows == [["a"], ["d"]]
    assert member.sources[-1].sample_members and not member.linked_rows


def test_verified_count_members_work_at_publication_and_revision(clients):
    from grammosaic.assistant.workflows.code_feedback import _chart_source
    from grammosaic.research.code_views import (
        SaveChart,
        read_view,
        read_visual_selection,
        save_chart,
    )

    client, _, _ = clients
    rid = create(client)["id"]
    root = f"/api/researches/{rid}"
    ctx = client.app.state.research, ok(client.get("/api/auth/me"))["id"], rid
    result = run(
        client, root, [],
        r"""import json
open('outputs/detail.csv','w').write('key,glottocode\nwals:a,aaab1111\nwals:b,aaab1111\nwals:c,\n')
open('outputs/pct.csv','w').write('g,pct,yes,all\nA,50,[1],"[1,0]"\nB,0,[],[2]\n')
links=[dict(source_rows_column=c, member_role=r, member_unit="语言", language_key_column="key")
       for c,r in [('yes','numerator'),('all','denominator')]]
view=dict(title='分组',chart=dict(kind='bar', source=dict(artifact_name='pct.csv'),
          x='g',y='pct',member_links=links),
          selections=[dict(id='one',label='甲',unit='组',
              sources=[dict(artifact_name='pct.csv',row_indices=[0])])])
open('outputs/pct.view.json','w').write(json.dumps(view))
""",
        *[dict(name="outputs/detail.csv", output="pct.csv", source_rows_column=k)
          for k in ("yes", "all")],
    )
    assert _chart_source(result, ["pct.csv"])["linked_records"] == {
        "pct.csv": {"yes": "outputs/detail.csv", "all": "outputs/detail.csv"}
    }
    artifact, = (a for a in result["artifacts"] if a["name"] == "pct.view.json")
    assert artifact["view"], artifact.get("view_error")
    args = *ctx, result["id"], artifact["name"]
    view = read_view(*args)
    assert not view.linked_rows
    mark, other = view.selections
    assert [s.derived_from for s in mark.sources] == [None, "yes", "all"]
    assert mark.sources[-1].language_key_column == "key"
    assert mark.sources[-1].glottocode_column == "glottocode"
    assert [s.row_indices for s in mark.sources] == [[0], [1], [1, 0]]
    assert [s.member_role for s in other.sources] == [None, "denominator"]
    assert len(other.sources) == 2 and other.sources[1].row_indices == [2]
    empty, = view.empty_members[other.id]
    assert (empty.artifact_name, empty.member_role, empty.records) == ("detail.csv", "numerator", 0)
    assert read_visual_selection(*args, [other.id]).items[0].empty_members == [empty]
    assert [(cell.count, cell.total) for cell in view.group_rates.cells] == [(1, 2), (0, 1)]
    manifest = view.original_manifest()
    first, = manifest["selections"]
    assert len(first["sources"]) == 1 and "linked_rows" not in manifest
    updated = save_chart(*ctx, result["id"], SaveChart(operation_id="second", **manifest))
    assert read_view(*ctx, result["id"], updated.name).selections == view.selections
    current = read_visual_selection(*ctx, result["id"], updated.name, ["one"])
    assert current.items[0].sources[-1].selection.rows == [
        ["wals:b", "aaab1111"], ["wals:a", "aaab1111"],
    ]


def test_invalid_or_ambiguous_positions_do_not_silently_create_members(clients):
    from grammosaic.assistant.workflows.code_feedback import _chart_source
    from grammosaic.errors import InvalidInputError
    from grammosaic.research.code_views import SaveChart, read_view, save_chart

    client, _, _ = clients
    rid = create(client)["id"]
    root = f"/api/researches/{rid}"
    ctx = client.app.state.research, ok(client.get("/api/auth/me"))["id"], rid
    value = run(
        client, root, [],
        r"""open('outputs/d.csv','w').write('key\none\ntwo\n')
open('outputs/g.csv','w').write('g,n,rows,ambiguous,empty,bad\nA,1,0,1,[],99\n')
""",
        *[dict(name="outputs/d.csv", output="g.csv", source_rows_column=c)
          for c in ("rows", "ambiguous", "empty", "bad")],
        dict(name="outputs/absent.csv", output="g.csv", source_rows_column="ambiguous"),
    )

    def save(*specs):
        links = [dict(source_rows_column=col, member_role=role, member_unit="条")
                 for col, role in specs]
        chart = dict(kind="bar", source=dict(artifact_name="g.csv"), x="g", y="n",
                     member_links=links)
        cmd = SaveChart(operation_id=uuid4().hex, title="条数", chart=chart)
        return save_chart(*ctx, value["id"], cmd)

    available = _chart_source(value, ["g.csv"])["linked_records"]["g.csv"]
    assert set(available) == {"rows", "empty"}
    g = next(a for a in value["artifacts"] if a["name"] == "g.csv")
    assert g["unresolved_row_links"] == [
        {"name": "outputs/d.csv", "source_rows_column": "bad"},
        {"name": "outputs/absent.csv", "source_rows_column": "ambiguous"},
    ]
    plain = read_view(*ctx, value["id"], save().name)
    assert all(x.source_rows_column != "bad" for x in plain.linked_rows["row:0"])
    for column in ("ambiguous", "bad", "unknown"):
        with pytest.raises(InvalidInputError, match="one verified CSV source"):
            save((column, None))
    with pytest.raises(InvalidInputError, match="complete denominator"):
        save(("rows", "numerator"), ("empty", "denominator"))


def test_change_can_link_overlapping_groups_but_cannot_exclude_an_input(clients):
    from grammosaic.errors import InvalidInputError
    from grammosaic.research.code_views import SaveChart, read_visual_selection, save_chart

    client, _, _ = clients
    rid = create(client)["id"]
    root = f"/api/researches/{rid}"
    ctx = client.app.state.research, ok(client.get("/api/auth/me"))["id"], rid
    value = run(
        client, root, [],
        r"""open('outputs/members.csv','w').write('key\none\ntwo\n')
open('outputs/delta.csv','w').write('group,change,before,removed\nA,-2,"[0,1]",[1]\n')
""",
        *[dict(name="outputs/members.csv", output="delta.csv", source_rows_column=c)
          for c in ("before", "removed")],
    )
    links = [dict(source_rows_column=col, member_unit="语言", member_group=group)
             for col, group in [("before", "原组"), ("removed", "调整时移出")]]

    def save():
        chart = dict(kind="bar", source=dict(artifact_name="delta.csv"),
                     x="group", y="change", member_links=links)
        cmd = SaveChart(operation_id=uuid4().hex, title="变化", chart=chart)
        return save_chart(*ctx, value["id"], cmd)

    links[1]["member_role"] = "excluded"
    with pytest.raises(InvalidInputError, match=r"members\.csv.*excluded.*member_group"):
        save()
    del links[1]["member_role"]
    file = save()
    mark, = read_visual_selection(*ctx, value["id"], file.name, ["row:0"]).items
    members = [(s.member_group, s.selection.row_indices) for s in mark.sources if s.sample_members]
    assert members == [
        ("原组", [0, 1]), ("调整时移出", [1]),
    ]


def test_link_identity_and_order_survive_unknown_and_explicitly_empty_subsets(clients):
    from grammosaic.errors import ConflictError
    from grammosaic.research.code_views import SaveChart, read_visual_selection, save_chart
    from grammosaic.research.objects import ChartMemberFocus

    client, _, _ = clients
    rid = create(client)["id"]
    root = f"/api/researches/{rid}"
    ctx = client.app.state.research, ok(client.get("/api/auth/me"))["id"], rid
    result = run(
        client, root, [],
        r"""open('outputs/d.csv','w').write('first,second\nwals:a,wals:x\nwals:b,wals:y\nwals:c,wals:z\n')
open('outputs/g.csv','w').write('g,p,all,reverse,yes,other\nA,50,"[0,1]","[1,0]",[1],[]\nB,0,[2],[2],[],[]\n')
""",
        *[dict(name="outputs/d.csv", output="g.csv", source_rows_column=k)
          for k in ("reverse", "yes", "other", "all")],
    )
    run_id = result["id"]
    base = dict(source_rows_column="all", member_role="denominator",
                member_unit="language", language_key_column="first")

    def read(*links, selections=None):
        spec = SaveChart(
            operation_id=uuid4().hex, title="两组比例", selections=selections or [],
            chart=dict(kind="bar", source=dict(artifact_name="g.csv"), x="g", y="p",
                       member_links=[base, *links]),
        )
        saved = save_chart(*ctx, run_id, spec)
        ids = ["a" if selections else "row:0", "row:1"]
        return read_visual_selection(*ctx, run_id, saved.name, ids)

    def focus(role, indices, comparison):
        return ChartMemberFocus(run_id=run_id, artifact_name="d.csv", role=role,
                                row_indices=indices, reference_rows=comparison)

    selection = read()
    first = selection.model_copy(update={"items": selection.items[:1]})
    first.verify_focus(focus("denominator", [0, 1], [0, 1]))
    for role, rows in (("numerator", []), ("remainder", [0, 1])):
        with pytest.raises(ConflictError):
            first.verify_focus(focus(role, rows, [0, 1]))
    num = dict(source_rows_column="yes", member_role="numerator",
               member_unit="language", language_key_column="first")
    both = read(num)
    assert {link.source_rows_column: link.row_indices for link in both.items[0].linked_rows} == {
        "reverse": [1, 0], "other": [],
    }
    assert {link.source_rows_column: link.row_indices for link in both.items[1].linked_rows} == {
        "reverse": [2], "other": [],
    }
    both.verify_focus(focus("remainder", [0, 2], [0, 1, 2]))
    second = both.model_copy(update={"items": both.items[1:]})
    second.verify_focus(focus("numerator", [], [2]))
    second.verify_focus(focus("remainder", [2], [2]))
    for changed in ({"member_unit": "variety"}, {"language_key_column": "second"}):
        mismatch = read({**num, **changed})
        other = mismatch.model_copy(update={"items": mismatch.items[1:]})
        with pytest.raises(ConflictError):
            other.verify_focus(focus("remainder", [2], [2]))
    # A known numerator for A does not establish the missing one for B.
    partial = read(selections=[dict(id="a", label="A", unit="组", sources=[
        dict(artifact_name="g.csv", row_indices=[0]),
        dict(artifact_name="d.csv", row_indices=[1], sample_members=True,
             member_role="numerator", member_unit="language", language_key_column="first"),
    ])])
    partial.verify_focus(focus("denominator", [0, 1, 2], [0, 1, 2]))
    for role, rows in (("numerator", [1]), ("remainder", [0, 2])):
        with pytest.raises(ConflictError):
            partial.verify_focus(focus(role, rows, [0, 1, 2]))


def test_correction_tracks_only_declared_rows_and_their_plotted_marks(clients, monkeypatch):
    from grammosaic.research import code, code_views
    from tests.fixtures.inquiry import answers, decide, save, seed

    client, _, _ = clients
    study = create(client)["id"]
    root = f"/api/researches/{study}"
    owner = ok(client.get("/api/auth/me"))["id"]
    service = client.app.state.research
    source, result = mapped(client, root)
    identity = result["id"]
    table = dict(kind="code", id=identity, artifact_name="count.csv")

    def chart(operation):
        saved = code_views.save_chart(
            service, owner, study, identity, code_views.SaveChart(
                operation_id=operation, title="记录数",
                chart=dict(kind="bar", source={"artifact_name": "count.csv"}, x="group", y="n"),
            )
        )
        return {**table, "artifact_name": saved.name}

    view = chart("chart-one")
    # Choose by the rendered member relation, never by matching counts or captions.
    def mark(view, i):
        return next(
            item["target"] for item in trace(client, root, {**table, "row_indices": [i]})["uses"]
            if item["target"].get("artifact_name") == view["artifact_name"]
        )

    first, second = mark(view, 0), mark(view, 1)
    assert set(first["selection_ids"]).isdisjoint(second["selection_ids"])
    assert not trace(client, root, {**table, "row_indices": [0], "column": "records"})["uses"]
    control = run(
        client, root, [dict(kind="upload", name="possible", file_id=source["id"])],
        "print('constant')",
    )
    items = {
        "a": {**table, "row_indices": [0]}, "b": {**table, "row_indices": [1]},
        "mark-a": first, "mark-b": second, "b-only": {**table, "artifact_name": "other.csv"},
        "unresolved": {**table, "artifact_name": "mistake.csv"},
        "mount": dict(kind="code", id=control["id"], pointer="/stdout"),
    }
    q = save(client, root, dict(kind="question", text="两组记录数分别是多少？"))["id"]
    for key, address in items.items():
        seed(service, study, key, [address])
        decide(client, root, "apply", question_id=q, record_id=key)
    correction = {**source, "row_indices": [3]}
    assert any(e["role"] == "available" and e["target"]["id"] == control["id"]
               for e in trace(client, root, correction)["uses"])

    def unexpected(*args, **kwargs):
        raise AssertionError("Opening another run is unnecessary for propagation.")

    with monkeypatch.context() as m:
        m.setattr(code, "read_artifact", unexpected)
        m.setattr(code, "calculation_input", unexpected)
        m.setattr(code_views, "read_view", unexpected)
        event = decide(
            client,
            root,
            "correct_fact",
            source={k: v for k, v in correction.items() if k != "version"},
        )
        assert event["decision"]["source"] == {**correction, "artifact_name": None}
        result = answers(client, root, q)
    assert {k for k, item in result.items() if item["status"] == "pending"} == {
        "a", "mark-a", "unresolved"
    }
    assert result["mark-a"]["causes"][0]["kind"] == "fact"
    assert result["unresolved"]["causes"][0]["kind"] == "uncertain"
    assert trace(client, root, first)["corrections"][0]["source"] == event["decision"]["source"]
    assert "corrections" not in trace(client, root, second)
    assert "corrections" not in trace(client, root, {**source, "row_indices": [2]})
    later = chart("chart-two")
    assert trace(client, root, mark(later, 0))["corrections"][0]["kind"] == "fact"
    assert "corrections" not in trace(client, root, mark(later, 1))
    with service.database.session() as session:
        assert set(
            session.scalars(select(CodeRunRow.id).where(CodeRunRow.research_id == study))
        ) == {identity, control["id"]}
