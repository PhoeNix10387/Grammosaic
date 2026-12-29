"""The same edition may be in force for several questions and several purposes."""

from tests.fixtures.inquiry import answers, decide, seed
from tests.fixtures.knowledge import (
    amend,
    baseline,
    command,
    ok,
    question,
    read,
    run,
    study,  # noqa: F401
)


def _selected(f):
    return {
        (q["id"], e["decision"]["purpose"]): e["complete_file"]
        for q in ok(f.a.get(f.base + "/choices"))["questions"]
        for e in q["uses"]
        if "complete_file" in e
    }


def test_same_edition_used_for_two_purposes_and_two_questions(study):  # noqa: F811
    f = study
    q, other = question(f, "领属结构"), question(f, "亲属关系")
    a = baseline(f)
    keys = [(q, "比较分组"), (q, "纳入范围"), (other, "比较分组")]
    first, *rest = [
        ok(f.a.post(f.base + "/adopt", json=command(quest, a, purpose=purpose)))
        for quest, purpose in keys
    ]
    mounts = _selected(f)
    script = """import csv
from pathlib import Path
for table in sorted(Path("files").glob("*.csv")):
    labels = "".join(row["category"] for row in csv.DictReader(table.open()))
    print(labels)
    (Path("outputs") / (table.stem + ".txt")).write_text(labels)
"""
    names = ["comparison", "scope", "other"]
    files = [
        dict(mounts[quest["id"], purpose], name=name + ".csv")
        for (quest, purpose), name in zip(keys, names, strict=True)
    ]
    assert [m["adoption_id"] for m in files] == [entry["id"] for entry in (first, *rest)]
    choices = dict(
        estimand="分组",
        sample_selection="按语言",
        weighting="相同",
        method="逐行读出",
        calculation_inputs=[dict(name=n + ".csv", output=n + ".txt") for n in names],
    )
    before = run(f, script, files, science_choices=choices)
    assert before.status == "succeeded", (before.error, before.stderr)
    assert before.stdout.split() == ["YYYY"] * 3
    for (quest, purpose), name, item in zip(keys, names, before.resolved_files, strict=True):
        binding = item.provenance["knowledge_use"]
        assert (binding["question_id"], binding["purpose"]) == (quest["id"], purpose)
        seed(
            f.service,
            f.id,
            name,
            [dict(kind="code", id=before.id, artifact_name=name + ".txt")],
            scope_basis="current",
        )
        decide(f.a, f.root, "apply", question_id=quest["id"], record_id=name)

    revised = amend(f, a, [dict(key=["1"], values={"category": "N"}, reason="核对后改判")])
    assert _selected(f) == mounts
    ok(f.a.post(f.base + "/adopt", json=command(q, revised, first)))
    current = _selected(f)
    changed = q["id"], "比较分组"
    assert {k for k in current if current[k] != mounts[k]} == {changed}
    assert current[changed]["edition_id"] == revised["id"]
    for quest, affected in ((q, {"comparison"}), (other, set())):
        states = answers(f.a, f.root, quest["id"])
        assert {k for k, v in states.items() if v["status"] == "pending"} == affected

    for stale in (files[0], dict(files[0], adoption_id=current[changed]["adoption_id"])):
        rejected = run(f, script, [stale])
        assert rejected.status == "failed" and "采用" in rejected.error
        assert not rejected.artifacts
    files[0] = dict(current[changed], name="comparison.csv")
    updated = run(f, script, files, science_choices=choices)
    assert updated.stdout.split() == ["YNYY", "YYYY", "YYYY"]
    frozen = read(f, a)["table"]["complete_file"]
    assert "adoption_id" not in frozen
    assert run(f, script, [dict(frozen, name="a.csv")]).stdout.strip() == "YYYY"
