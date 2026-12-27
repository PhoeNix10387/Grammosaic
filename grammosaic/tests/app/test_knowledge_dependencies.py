"""A saved table's row addresses govern both tracing and question-specific corrections."""
# ruff: noqa: F401,F811

import pytest

from grammosaic.research import code_views
from tests.fixtures.inquiry import answers, decide, seed
from tests.fixtures.inquiry import save as save_inquiry
from tests.fixtures.knowledge import (
    amend,
    baseline,
    coding,
    command,
    entry,
    ok,
    question,
    read,
    run,
    save,
    study,
    upload,
)
from tests.fixtures.workspace import op


def trace(f, target):
    return ok(f.a.post(f.root + "/evidence/trace", json=target))


def apply(f, questions, label, target, scope="current"):
    seed(f.service, f.id, label, [target], scope_basis=scope)
    for q in questions:
        decide(f.a, f.root, "apply", question_id=q["id"], record_id=label)


def pending(f, q):
    return {
        key: item["causes"][0]["kind"]
        for key, item in answers(f.a, f.root, q["id"]).items()
        if item["status"] == "pending"
    }


def cell(table, *indices, column="category"):
    return dict(table, row_indices=list(indices), column=column)


@pytest.mark.parametrize("kind", ["upload", "artifact"])
def test_corrections_follow_selected_columns_retained_rows_and_edits(study, kind):
    f = study
    q = question(f, "哪些编码来自原件？")
    raw = "language,category,why,extra\nA,Y,p1,x\nB,N,p2,x\nC,Y,p3,x\nD,N,p4,x\n"
    if kind == "upload":
        up = upload(f, raw)
        source = dict(kind=kind, id=up["id"], version=up["sha256"])
        origin = dict(kind=kind, file_id=up["id"])
    else:
        script = f"open('outputs/classes.csv','w').write({raw!r})"
        result = run(f, script, [])
        assert result.status == "succeeded", (result.error, result.stderr)
        source = dict(kind="code", id=result.id, artifact_name="classes.csv")
        origin = dict(kind=kind, run_id=result.id, artifact_name="classes.csv")
    (parent,) = save(f, coding(origin))
    crop = dict(key=["A"], exclude=True, reason="范围外")
    child = amend(
        f,
        parent,
        [
            crop,
            dict(key=["C"], values={"category": "N"}, reason="另行判读"),
            dict(key=["B"], values={"why": "修订引文"}, reason="只改出处"),
        ],
    )
    before, after = parent["target"], child["target"]
    selected = cell(source, 2, 1)
    (note,) = save(f, entry(selected))
    for label, position in {
        "direct": selected,
        "copied": cell(before, 1),
        "retained": cell(after, 0),
        "recoded": cell(after, 1),
        "other": cell(after, 2),
        "other-column": cell(after, 0, column="why"),
        "ordinary-note": note["target"],
    }.items():
        apply(f, [q], label, position)

    def links(target, direction, edition):
        return {
            (link["role"], tuple(address["row_indices"]), address["column"])
            for link in trace(f, target)[direction]
            if (address := link["target"])["id"] == edition["id"]
        }

    assert links(selected, "uses", before) == {("bound", (2, 1), "category")}
    assert links(cell(before, 2, 1), "uses", after) == {
        ("bound", (0,), "category"),
        ("unknown", (1,), "category"),
    }
    assert links(cell(after, 1, 0), "inputs", before) == {
        ("bound", (1,), "category"),
        ("unknown", (2,), "category"),
    }
    assert not links(cell(source, 1, column="extra"), "uses", before)
    assert not links(cell(before, 0), "uses", after)
    decide(f.a, f.root, "correct_fact", source=selected)
    assert pending(f, q) == {
        "direct": "fact",
        "copied": "fact",
        "retained": "fact",
        "recoded": "uncertain",
    }
    for index, expected in [(0, ["fact"]), (1, ["uncertain"]), (2, [])]:
        got = trace(f, cell(after, index))
        assert [x["kind"] for x in got.get("corrections", [])] == expected
        assert got["original"]["table"]["rows"][0][1] == "N"
    # Re-saving a projection after the correction cannot discard the warning.
    later = amend(f, parent, [crop])
    copied = trace(f, cell(later["target"], 1))
    assert copied["corrections"][0]["kind"] == "fact"
    assert copied["original"]["table"]["rows"][0][1] == "Y"


CALCULATE = """import csv, json
from pathlib import Path
rows = list(csv.DictReader(open("files/data.csv")))
out = Path("outputs")
yes = [int(r["category"] == "Y") for r in rows]
rate = sum(yes) / len(rows)
with (out / "summary.csv").open("w") as dest:
    csv.writer(dest).writerows([["group","rate"], ["all", rate]])
with (out / "members.csv").open("w") as dest:
    csv.writer(dest).writerows([["rate","rows"], [rate, json.dumps(list(range(len(rows))))]])
with (out / "detail.csv").open("w") as dest:
    w = csv.writer(dest).writerow
    w(["language", "value", "row"])
    for i in reversed(range(len(rows))):
        w([rows[i]["language"], yes[i], i])
fixed = {fixed}
(out / "fixed.csv").write_text("rate\\n" + str(sum(yes[i] for i in fixed) / len(fixed)) + "\\n")
(out / "independent.csv").write_text("rate\\n1.0\\n")
"""


def calculate(f, table, analysis, fixed):
    result = run(
        f,
        CALCULATE.format(fixed=fixed),
        [dict(read(f, table)["table"]["complete_file"], name="data.csv")],
        analysis_id=analysis,
        science_choices=dict(
            estimand="Y 的比例",
            sample_selection="全部语言，另对照指定行",
            weighting="每种语言一次",
            method="计数",
            calculation_inputs=[
                dict(name="data.csv", output="summary.csv"),
                dict(name="data.csv", output="members.csv", source_rows_column="rows"),
                dict(name="data.csv", output="detail.csv", source_rows_column="row", rowwise=True),
                dict(name="data.csv", output="fixed.csv", row_indices=fixed),
            ],
        ),
    )
    assert result.status == "succeeded", (result.error, result.stderr)
    return dict(kind="code", id=result.id, artifact_name="summary.csv")


def mark(f, table, x, y):
    chart = code_views.save_chart(
        f.service,
        f.owner,
        f.id,
        table["id"],
        code_views.SaveChart(
            **op(
                title="对照原始记录",
                chart=dict(kind="bar", source={"artifact_name": table["artifact_name"]}, x=x, y=y),
            )
        ),
    )
    return next(
        link["target"]
        for link in trace(f, cell(table, 0, column=y))["uses"]
        if link["target"].get("artifact_name") == chart.name
    )


@pytest.mark.parametrize("size,fixed,expected", [(4, [0, 2], "0.8"), (1, [0], "0.5")])
def test_population_growth_distinguishes_summary_cells_from_fixed_membership(
    study, size, fixed, expected
):
    f = study
    analysis = ok(f.a.post(f.root + "/analyses", json=op(title="总体和逐行对照")))["id"]
    questions = [
        save_inquiry(
            f.a,
            f.root,
            dict(
                kind="question",
                text=title,
                uses=[dict(analysis_id=analysis, role=role, purpose="计算比例")],
            ),
        )
        for title, role in (("Y 的比例是多少？", "support"), ("原记录是否都为 Y？", "check"))
    ]
    current, other = questions
    # With a single Y both the summary and the detail map to exactly one input.
    rows = [
        dict(language=str(i), category="Y" if i < size else "N", why="A") for i in range(size + 1)
    ]
    old, new = save(f, *(coding(dict(kind="manual", records=r)) for r in (rows[:size], rows[::-1])))
    url = f.base + "/adopt"
    first, _ = [ok(f.a.post(url, json=command(q, old))) for q in questions]
    summary = calculate(f, old, analysis, fixed)
    rate = cell(summary, 0, column="rate")
    detail = dict(summary, artifact_name="detail.csv")
    assert trace(f, rate)["original"]["table"]["rows"] == [["all", "1.0"]]
    for label, target in {
        "summary": summary,
        "rate": rate,
        "aggregate-mark": mark(f, summary, "group", "rate"),
        "listed-members": dict(rate, artifact_name="members.csv"),
        "detail": detail,
        "direct": cell(old["target"], 0),
        "detail-cell": cell(detail, 0, column="value"),
        "detail-mark": mark(f, detail, "language", "value"),
        "explicit-subset": dict(rate, artifact_name="fixed.csv"),
        "undeclared": dict(rate, artifact_name="independent.csv"),
        "historical": rate,
    }.items():
        apply(f, questions, label, target, "frozen" if label == "historical" else "current")
    ok(f.a.post(url, json=command(current, new, first, change="coverage")))
    assert pending(f, current) == {
        label: "uncertain"
        for label in ("summary", "rate", "aggregate-mark", "listed-members", "detail")
    }
    assert not pending(f, other)
    rerun = calculate(f, new, analysis, fixed)
    assert trace(f, cell(rerun, 0, column="rate"))["original"]["table"]["rows"] == [
        ["all", expected]
    ]
    assert trace(f, rate)["original"]["table"]["rows"] == [["all", "1.0"]]


def test_equal_keys_or_identical_bytes_do_not_align_different_originals(study):
    f = study
    q = question(f, "原来的首条记录是否仍适用？")
    raw = "language,category,why\nA,Y,p1\nB,N,p2\n"
    a, b = (upload(f, raw, filename) for filename in ("first.csv", "second.csv"))
    assert a["id"] != b["id"] and a["sha256"] == b["sha256"]
    old, other, same = save(
        f, *(coding(dict(kind="upload", file_id=item["id"])) for item in (a, b, a))
    )
    url = f.base + "/adopt"
    first = ok(f.a.post(url, json=command(q, old)))
    apply(f, [q], "one-row", cell(old["target"], 0))
    next_use = ok(f.a.post(url, json=command(q, other, first, change="coverage")))
    assert pending(f, q) == {"one-row": "uncertain"}
    ok(f.a.post(url, json=command(q, same, next_use, change="source")))
    assert not pending(f, q)


def test_only_an_adjudicated_replacement_cell_avoids_its_own_warning(study):
    f = study
    q = question(f, "替代读法是否仍要核对？")
    base = baseline(f)

    def recode(value):
        revision = amend(f, base, [dict(key=["0"], values={"category": value}, reason="重新核查")])
        return cell(revision["target"], 0)

    original = cell(base["target"], 0)
    corrected, retained, alternative = recode("N"), recode("Y"), recode("?")
    for label, location in (
        ("original", original),
        ("corrected", corrected),
        ("alternative", alternative),
        ("retained", retained),
    ):
        apply(f, [q], label, location)
    seed(f.service, f.id, "both", [corrected, original])
    decide(f.a, f.root, "apply", question_id=q["id"], record_id="both")
    decide(f.a, f.root, "correct_fact", source=original, replacement=corrected)
    assert pending(f, q) == {
        "original": "fact",
        "both": "fact",
        "alternative": "uncertain",
        "retained": "fact",
    }
    assert not trace(f, corrected).get("corrections")
    assert trace(f, alternative)["corrections"][0]["kind"] == "uncertain"
    assert trace(f, original)["original"]["table"]["rows"][0][1] == "Y"
    # A nominal replacement that kept the erroneous value is still an exact copy.
    decide(f.a, f.root, "correct_fact", source=original, replacement=retained)
    assert [cause["kind"] for cause in trace(f, retained)["corrections"]] == ["fact", "fact"]


@pytest.mark.parametrize("different", ["value", "label", "statement", "decision", "identical"])
def test_handwritten_extension_requires_confirmed_unchanged_definitions(study, different):
    f = study
    q = question(f, "旧表第一条是否仍适用？")
    old = baseline(f)
    rows = [dict(language=str(i), category="Y", why="A") for i in range(5)]
    if different == "identical":
        rows.pop()
    new = coding(dict(kind="manual", records=rows))
    if different == "value":
        rows[3]["category"] = "N"
    if different == "label":
        new["table"]["labels"] = [dict(column="category", code="Y", label="共同词形")]
    if different == "statement":
        new["statement"] = "按词形是否相同判读。"
    (revised,) = save(f, new)
    url = f.base + "/adopt"
    first = ok(f.a.post(url, json=command(q, old)))
    apply(f, [q], "one-row", cell(old["target"], 0))
    mode = "source" if different == "decision" else "coverage"
    ok(f.a.post(url, json=command(q, revised, first, change=mode)))
    assert pending(f, q) == {"one-row": "uncertain"}
