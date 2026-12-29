"""A free analysis can start with an upload or a study coding, without a sample."""

from uuid import uuid4

from grammosaic.research.objects import RecordTarget
from grammosaic.storage.workspace import CodeRunRow
from tests.fixtures.knowledge import coding, new_study, ok, read, run, save, upload
from tests.fixtures.knowledge import study as study
from tests.fixtures.workspace import op


def inputs(f):
    original = upload(f, "language,category,why\nA,Y,private-A\nB,N,private-B\n")
    mount = dict(kind="upload", file_id=original["id"])
    (edition,) = save(f, coding(mount))
    return original, mount, read(f, edition)


def choices(*uses):
    return dict(
        estimand="语言数",
        sample_selection="所有记录",
        weighting="每种语言一次",
        method="按语言计数",
        calculation_inputs=list(uses),
    )


def test_only_the_mounted_coding_appears_when_its_upload_is_not_a_script_input(study):
    f = study
    original, _, edition = inputs(f)
    result = run(
        f,
        """import csv
rows = list(csv.DictReader(open("files/rows.csv")))
with open("outputs/observations.csv", "w") as output:
    writer = csv.writer(output)
    writer.writerow(["language", "source_row"])
    for i, row in enumerate(rows):
        writer.writerow([row["language"], i])
""",
        [dict(edition["table"]["complete_file"], name="rows.csv")],
        science_choices=choices(
            dict(name="rows.csv", output="observations.csv", source_rows_column="source_row")
        ),
    )
    assert result.status == "succeeded", (result.error, result.stderr)
    (usage,) = ok(f.a.get(f.root + "/materials/uses"))["runs"]
    (item,) = usage["originals"]
    assert item["target"] == edition["target"] and item["name"] == "rows.csv"
    assert item["outputs"] == [dict(name="observations.csv", source_rows_column="source_row")]
    assert original["id"] not in str(usage)
    output = dict(kind="code", id=result.id, artifact_name="observations.csv")
    trace = ok(f.a.post(f.root + "/evidence/trace", json=output))
    (declared,) = [link["target"] for link in trace["inputs"] if link["role"] == "declared"]
    assert RecordTarget.model_validate(declared) == RecordTarget.model_validate(item["target"])


def test_study_coding_and_uploaded_bytes_reopen_after_reuse_and_revision(study):
    f = study
    original, mount, edition = inputs(f)
    analysis = ok(f.a.post(f.root + "/analyses", json=op(title="按观察计数")))
    first = run(
        f,
        """import csv
coded = list(csv.DictReader(open("files/rows.csv")))
raw = list(csv.DictReader(open("files/original.csv")))
assert coded == raw
open("outputs/detail.csv","w").write("language,row\\nA,0\\nB,1\\n")
open("outputs/summary.csv","w").write('count,records\\n2,"[0,1]"\\n')
open("outputs/other.csv","w").write("n\\n3\\n")
""",
        [
            dict(edition["table"]["complete_file"], name="rows.csv"),
            dict(mount, name="original.csv"),
            dict(mount, name="unused.csv"),
        ],
        analysis_id=analysis["id"],
        science_choices=choices(
            dict(name="rows.csv", output="detail.csv", source_rows_column="row"),
            dict(name="original.csv", output="detail.csv", source_rows_column="row"),
            dict(name="unused.csv", output="absent.csv"),
            dict(name="outputs/detail.csv", output="summary.csv", source_rows_column="records"),
        ),
    )
    assert first.status == "succeeded", (first.error, first.stderr)
    second = run(
        f,
        "print(open('files/total').read())",
        [
            dict(kind="artifact", run_id=first.id, artifact_name=file, name=name)
            for name, file in (
                ("total", "summary.csv"),
                ("available", "detail.csv"),
                ("none", "other.csv"),
            )
        ],
        science_choices=choices(dict(name="total", output="stdout", row_indices=[0])),
    )
    assert second.status == "succeeded", (second.error, second.stderr)
    save(f, dict(coding(mount), title="新版", revises=edition["id"]))
    upload(f, "language,category,why\nX,N,other\n", original["filename"])

    links = ok(f.a.get(f.root + "/materials/uses"))
    runs = {entry["run_id"]: entry for entry in links["runs"]}
    assert set(runs) == {first.id, second.id}
    assert runs[first.id]["analysis_id"] == analysis["id"]
    assert {entry["analysis_id"] for entry in links["analyses"]} == {
        analysis["id"],
        runs[second.id]["analysis_id"],
    }
    assert not runs[first.id]["inputs"] and not runs[first.id]["materials"]
    direct = [item for item in runs[first.id]["originals"] if "source" not in item]
    by_name = {item["name"]: item for item in direct}
    assert set(by_name) == {"rows.csv", "original.csv", "unused.csv"}
    assert by_name["unused.csv"]["outputs"] == []
    upload_target = dict(kind="upload", id=original["id"], version=original["sha256"])
    targets = {"rows.csv": edition["target"], "original.csv": upload_target}
    for name, target in targets.items():
        item = by_name[name]
        assert item["target"] == target
        assert item["outputs"] == [dict(name="detail.csv", source_rows_column="row")]
        trace = ok(f.a.post(f.root + "/evidence/trace", json=item["target"]))
        assert trace["title"] == item["title"]
        assert trace["original"]["sha256"] == (
            original["sha256"] if name == "original.csv" else edition["table"]["sha256"]
        )
    sibling = [item for item in runs[first.id]["originals"] if "source" in item]
    remounts = runs[second.id]["originals"]
    assert len(sibling) == 2 and len(remounts) == 4
    for items, name, file, outputs in (
        (
            sibling,
            "outputs/detail.csv",
            "detail.csv",
            [dict(name="summary.csv", source_rows_column="records")],
        ),
        (remounts, "total", "summary.csv", [dict(name="stdout", selected_rows=1)]),
        (remounts, "available", "detail.csv", []),
    ):
        matches = [item for item in items if item["name"] == name]
        assert sorted((item["target"] for item in matches), key=lambda t: t["kind"]) == [
            edition["target"],
            upload_target,
        ]
        for item in matches:
            assert item["source"] == dict(run_id=first.id, artifact_name=file)
            assert item["outputs"] == outputs
    assert all(text not in str(links) for text in ("private-A", "import csv", "other.csv", "新版"))


def test_only_verified_local_editions_and_uploads_can_appear_as_originals(study):
    f = study
    original, _, edition = inputs(f)
    foreign, _, other = inputs(new_study(f))
    assert foreign["sha256"] == original["sha256"]
    assert other["table"]["sha256"] == edition["table"]["sha256"]

    def table(name, source=edition, **meta):
        return dict(
            kind="knowledge",
            name=name,
            sha256=source["table"]["sha256"],
            provenance=dict(edition_id=source["id"], **meta),
        )

    mounts = [
        table("foreign", other),
        table("temporary", borrowed=True),
        table("replay", input_name="source.csv"),
        dict(table("mismatch"), sha256="0" * 64),
        dict(
            kind="upload", name="other", sha256=foreign["sha256"], provenance=dict(upload=foreign)
        ),
        dict(kind="upload", name="wrong", sha256="0" * 64, provenance=dict(upload=original)),
        dict(kind="script", name="main.py", provenance=dict(upload=original)),
    ]
    with f.service.database.session() as session:
        session.add(
            CodeRunRow(
                id=uuid4().hex,
                operation_id=uuid4().hex,
                research_id=f.id,
                payload=dict(title="不可用", status="succeeded", resolved_files=mounts),
            )
        )
        session.commit()
    assert ok(f.a.get(f.root + "/materials/uses"))["runs"] == []
