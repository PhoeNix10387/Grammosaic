"""Direct citations keep live corrections alongside the intact delivered report."""

import pytest

from grammosaic.app import reports
from grammosaic.research.inquiry import published_reports
from grammosaic.storage.workspace import ReportRow
from tests.fixtures.assistant.report_author import draft, writing_task
from tests.fixtures.inquiry import decide
from tests.fixtures.knowledge import amend, coding, ok, read, run, save, upload
from tests.fixtures.knowledge import study as study
from tests.fixtures.workspace import op

GENERATE = "workspace.report.generate"
READ = "workspace.report.read"


@pytest.fixture
def write(study):
    tools, ctx, store = writing_task(study.a, study.config, ok(study.a.get(study.root)))

    def call(name, **args):
        result = tools.call(ctx, name, args)
        assert result.status == "ok", result.error
        if name != GENERATE:
            assert store.write(
                ctx.task_id,
                ctx.task_generation,
                "tool_completed",
                {},
                artifact=result.model_dump(mode="json"),
            )
        return result

    yield call
    tools.close()


def _uploaded(file, row):
    return dict(
        kind="upload", id=file["id"], version=file["sha256"], row_indices=[row], column="category"
    )


def _read(write, rid, mode="body"):
    return write(READ, report_id=rid, reading=mode).data["value"]


def _publish(write, rid):
    result = write(GENERATE, report_id=rid, complete=True).data["value"]
    assert result["publication"] == "published" and result["report_id"] == rid
    return result


def _claim_ids(study, rid):
    doc = _payload(study, rid)["materials"]["narrative"]
    return [claim["id"] for claim in doc["blocks"][0]["claims"]]


def _payload(study, rid):
    with study.service.database.session() as session:
        return session.get(ReportRow, rid).payload


@pytest.mark.parametrize("edited_row", [0, 1])
def test_new_correction_only_blocks_acceptance_where_the_proposal_uses_it(study, write, edited_row):
    f = study
    source = upload(f, "language,category\nA,Y\nB,N\n")
    ref = write("research.files", file_id=source["id"]).result_ref
    doc = draft(ref + "#/data/value/rows/0/1")
    doc["blocks"][0]["claims"][0]["text"] = "A 的记录为 Y。"
    doc["blocks"][0]["claims"] += [
        dict(
            doc["blocks"][0]["claims"][0],
            text="B 的记录为 N。",
            evidence_refs=[ref + "#/data/value/rows/1/1"],
        )
    ]
    original = write(GENERATE, report=doc).data["value"]["report_id"]
    paths = _claim_ids(f, original)
    _read(write, original)
    _publish(write, original)
    root = f.root + "/reports"
    ok(f.a.put(root + "/primary", json=dict(report_id=original, expected=None, maintain=True)))
    notice = write(
        GENERATE,
        report_id=original,
        suggestion="新材料限定了第一条记录的范围。",
        text_edits=[dict(claim_path=paths[0], before="A 的记录为 Y。", after="A 在此表中标作 Y。")],
    ).data["value"]
    choice = dict(report_id=notice["report_id"], decision="accept")
    decide(f.a, f.root, "correct_fact", source=_uploaded(source, edited_row))
    result = f.a.post(f"{root}/{original}/decision", json=choice)
    if edited_row == 0:
        assert result.status_code == 409 and "更正" in result.text
        assert [r["id"] for r in ok(f.a.get(root))] == [original]
        choice["decision"] = "decline"
        assert ok(f.a.post(f"{root}/{original}/decision", json=choice)) == original
    else:
        assert ok(result) == notice["report_id"]
        assert set(_read(write, notice["report_id"])["evidence_updates"]) == {paths[1]}


def test_title_change_and_reused_reading_keep_review_notes_on_each_edition(study, write):
    f = study
    source = upload(f, "language,category\nA,Y\nB,N\n")
    ref = write("research.files", file_id=source["id"]).result_ref
    location = ref + "#/data/value/rows/0/1"
    doc = draft(location)
    doc["blocks"][0]["claims"][0]["text"] = "A 的编码为 Y。"
    doc["blocks"][0]["claims"] += [
        dict(doc["blocks"][0]["claims"][0], text=text, evidence_refs=[link])
        for text, link in (
            ("B 的编码为 N。", ref + "#/data/value/rows/1/1"),
            ("第一行标识为 A。", ref + "#/data/value/rows/0/0"),
            ("记录来自上传的原表。", ref),
        )
    ]
    first = write(GENERATE, report=doc).data["value"]
    old = first["report_id"]
    paths = _claim_ids(f, old)
    assert "evidence_updates" not in first
    assert "evidence_updates" not in _read(write, old)
    original = _payload(f, old)
    event = decide(f.a, f.root, "correct_fact", source=_uploaded(source, 0))
    assert _payload(f, old) == original
    updates = _publish(write, old)["evidence_updates"]
    assert set(updates) == {paths[0], paths[3]}
    assert [(u["id"], u["kind"]) for u in updates[paths[0]]] == [(event["id"], "fact")]
    assert updates[paths[3]][0]["kind"] == "uncertain"

    revised = write(
        GENERATE,
        revision_of=old,
        report=dict(original["materials"]["narrative"], title="改过标题的报告"),
    ).data["value"]
    new = revised["report_id"]
    assert old != new and revised["evidence_updates"] == updates
    for mode in ("body", "details", "draft", "html", "figures"):
        assert _read(write, new, mode)["evidence_updates"] == updates
    assert _publish(write, new)["evidence_updates"] == updates

    # Re-reading the original result through a separate tool preserves its selected cell.
    alias = write("evidence.result", result_ref=location)
    another = write(GENERATE, report=draft(alias.result_ref)).data["value"]
    assert another["evidence_updates"] == {
        _claim_ids(f, another["report_id"])[0]: updates[paths[0]]
    }
    for rid in (old, new):
        saved = _payload(f, rid)
        assert "evidence_updates" not in saved
        assert saved["materials"]["evidence"] == original["materials"]["evidence"]
        public = ok(f.a.get(f.root + "/reports/" + rid))
        refreshed = ok(f.a.get(f.root + f"/reports/{rid}/judgments"))
        assert public["html"] == saved["html"]
        assert public["affected_passages"] == refreshed
        assert refreshed[paths[0]]["evidence_changes"] == updates[paths[0]]
        assert refreshed[paths[0]]["status"] == "review"
        assert refreshed[paths[3]]["status"] == "unresolved"
        assert _payload(f, rid) == saved
    with f.service.database.session() as session:
        history = {report.id: report for report in published_reports(session, f.id, [])}
    assert set(history) == {new, old}
    assert all(r.passages_to_review == r.unresolved_passages == 1 for r in history.values())


def test_corrected_projection_is_distinct_from_an_old_copy_and_undecided_recode(study, write):
    f = study
    source = upload(f, "language,category,why\nA,N,p1\nB,Y,p2\nC,N,p3\n")
    (table,) = save(f, coding(dict(kind="upload", file_id=source["id"])))
    crop = dict(key=["A"], exclude=True, reason="不在当前范围")
    change = dict(key=["B"], values={"category": "N"}, reason="按原始材料更正")
    corrected = amend(f, table, [crop, change])
    replacement = dict(corrected["target"], row_indices=[0], column="category")
    event = decide(
        f.a, f.root, "correct_fact", source=_uploaded(source, 1), replacement=replacement
    )
    late_copy = amend(f, table, [crop])
    separate = amend(f, table, [crop, dict(change, reason="独立判读")])

    # This page reverses the rows. Its initial focus is a different column.
    reading = write(
        "workspace.read",
        part="evidence",
        target=dict(late_copy["target"], row_indices=[1, 0], column="why"),
    )
    copied = reading.result_ref + "#/data/evidence/original/table/rows/1/1"
    neighbor = reading.result_ref + "#/data/evidence/original/table/rows/0/1"
    other_field = reading.result_ref + "#/data/evidence/original/table/rows/1/2"

    def cell(item):
        page = write("knowledge.rows", id=item["id"], rows=[0])
        return page.result_ref + "#/data/value/records/0/values/category"

    updated, recoded = cell(corrected), cell(separate)
    doc = draft(copied)
    doc["blocks"][0]["claims"][0]["text"] = "原版将 B 编作 Y。"
    doc["blocks"][0]["claims"] += [
        dict(doc["blocks"][0]["claims"][0], text=text, evidence_refs=links)
        for text, links in (
            ("更正后的 B 为 N。", [updated]),
            ("C 为 N。", [neighbor]),
            ("B 的出处为 p2。", [other_field]),
            ("另一版独立将 B 记为 N。", [recoded]),
            ("B 原作 Y，后来修订为 N。", [copied, updated]),
        )
    ]
    draft_receipt = write(GENERATE, report=doc).data["value"]
    paths = _claim_ids(f, draft_receipt["report_id"])
    updates = draft_receipt["evidence_updates"]
    assert {path: [item["kind"] for item in causes] for path, causes in updates.items()} == {
        paths[0]: ["fact"],
        paths[4]: ["uncertain"],
        paths[5]: ["fact"],
    }
    assert all(causes[0]["id"] == event["id"] for causes in updates.values())
    rid = draft_receipt["report_id"]
    assert _read(write, rid)["evidence_updates"] == updates
    assert _publish(write, rid)["evidence_updates"] == updates
    clean = write(GENERATE, report=draft(updated)).data["value"]
    assert "evidence_updates" not in clean
    clean_id = clean["report_id"]
    assert "evidence_updates" not in _read(write, clean_id)
    assert "evidence_updates" not in _publish(write, clean_id)
    assert not reports.read_report_updates(f.service, f.owner, f.id, clean_id)


def test_one_correction_is_shown_once_per_passage_even_when_it_also_affects_a_finding(study, write):
    f = study
    source = upload(f, "language,category\nA,Y\n")
    ref = write("research.files", file_id=source["id"]).result_ref + "#/data/value/rows/0/1"
    finding = write(
        "research.record.save",
        **op(
            title="A 的类别",
            basis="inference",
            record_type="finding",
            judgment_kind="observation",
            summary="A 的编码为 Y。",
            content="A 的编码为 Y。",
            evidence_refs=[ref],
        ),
    )
    doc = draft(ref)
    doc["blocks"][0]["claims"][0]["evidence_refs"].append(finding.result_ref)
    rid = write(GENERATE, report=doc).data["value"]["report_id"]
    _read(write, rid)
    assert "evidence_updates" not in _publish(write, rid)
    original = _payload(f, rid)
    event = decide(f.a, f.root, "correct_fact", source=_uploaded(source, 0))
    body = _read(write, rid)
    (change,) = body["judgment_updates"].values()
    assert [cause["id"] for cause in change["causes"]] == [event["id"]]
    assert "evidence_updates" not in body
    paths = _claim_ids(f, rid)
    passage = reports.read_report_updates(f.service, f.owner, f.id, rid)[paths[0]]
    assert passage.status == "review" and not passage.evidence_changes
    assert len(passage.citations) == 1
    # A delivery retry returns current direct changes without replacing the edition.
    assert _publish(write, rid)["evidence_updates"][paths[0]][0]["id"] == event["id"]
    assert _payload(f, rid) == original


def test_later_calculation_on_the_corrected_source_distinguishes_bound_and_possible_use(
    study, write
):
    f = study
    source = upload(f, "language,category,why\nA,N,p1\nB,Y,p2\n")
    (table,) = save(f, coding(dict(kind="upload", file_id=source["id"])))
    event = decide(
        f.a,
        f.root,
        "correct_fact",
        source=dict(kind="upload", id=source["id"], version=source["sha256"], row_indices=[1]),
    )
    script = """import csv
rows = list(csv.DictReader(open('files/data.csv')))
with open('outputs/detail.csv', 'w') as out:
    writer = csv.writer(out)
    writer.writerow(['value', 'original'])
    for i in reversed(range(len(rows))):
        writer.writerow([rows[i]['category'], i])
with open('outputs/total.csv', 'w') as out:
    csv.writer(out).writerows([['count'], [sum(r['category']=='Y' for r in rows)]])
"""
    result = run(
        f,
        script,
        [dict(read(f, table)["table"]["complete_file"], name="data.csv")],
        science_choices=dict(
            estimand="Y 的数量",
            sample_selection="全表",
            weighting="每个语言一次",
            method="计数",
            calculation_inputs=[
                dict(name="data.csv", output="detail.csv", source_rows_column="original"),
                dict(name="data.csv", output="total.csv"),
            ],
        ),
    )
    assert result.status == "succeeded", (result.error, result.stderr)

    def cited(file, index, column):
        target = dict(
            kind="code", id=result.id, artifact_name=file, row_indices=[index], column=column
        )
        return write("workspace.read", part="evidence", target=target).result_ref

    doc = draft(cited("detail.csv", 0, "value"))
    doc["blocks"][0]["claims"][0]["text"] = "B 在输出的首行。"
    doc["blocks"][0]["claims"] += [
        dict(
            doc["blocks"][0]["claims"][0],
            text="A 在输出的末行。",
            evidence_refs=[cited("detail.csv", 1, "value")],
        ),
        dict(
            doc["blocks"][0]["claims"][0],
            text="脚本又统计了 Y 的数量。",
            evidence_refs=[cited("total.csv", 0, "count")],
        ),
    ]
    saved = write(GENERATE, report=doc).data["value"]
    paths = _claim_ids(f, saved["report_id"])
    updates = saved["evidence_updates"]
    assert {p: [(c["kind"], c["id"]) for c in changes] for p, changes in updates.items()} == {
        paths[0]: [("fact", event["id"])],
        paths[2]: [("uncertain", event["id"])],
    }
    rid = saved["report_id"]
    assert _read(write, rid)["evidence_updates"] == updates
    assert _publish(write, rid)["evidence_updates"] == updates
