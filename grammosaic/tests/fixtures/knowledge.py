"""Independent, isolated owner and real workbench operations."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.research import code
from grammosaic.storage.workspace import ArtifactRow, TaskRow
from tests.fixtures.inquiry import save as add_question
from tests.fixtures.workspace import create, op, study_clients


def ok(response):
    assert response.is_success, response.text[:1500]
    return response.json()


@pytest.fixture
def study(tmp_path):
    for a, b, config in study_clients(tmp_path):
        study = create(a)
        owner = a.get("/api/auth/me").json()["id"]
        root = f"/api/researches/{study['id']}"
        yield SimpleNamespace(
            a=a,
            b=b,
            config=config,
            root=root,
            base=root + "/knowledge",
            owner=owner,
            service=a.app.state.research,
            id=study["id"],
        )


def upload(f, text, filename="classes.csv"):
    return ok(
        f.a.post(
            f.root + "/files",
            params=op(filename=filename, purpose="data"),
            content=text.encode() if isinstance(text, str) else text,
            headers={"Content-Type": "application/octet-stream"},
        )
    )


def save(f, *entries):
    return ok(f.a.post(f.base, json=op(entries=list(entries))))


def receipt(f, *results, status="succeeded"):
    task_id = str(uuid4())
    with f.service.database.session() as session:
        session.add(
            TaskRow(
                id=task_id,
                research_id=f.id,
                kind="assistant",
                status=status,
                version=1,
                generation=1,
                payload={"input": {"id": f.id, "view": {}}, "result": {}},
            )
        )
        session.flush()
        for r in results:
            session.add(ArtifactRow(task_id=task_id, ref=r["result_ref"], payload=r))
        session.commit()
    return task_id


def entry(target, **kw):
    return (
        dict(
            kind="annotation",
            title="Maybrat 的类别",
            statement="只把这条读作同类",
            scope="亲属词和身体部位词",
            sources=[{"target": target}],
        )
        | kw
    )


def new_study(f):
    rid = create(f.a)["id"]
    root = "/api/researches/" + rid
    return SimpleNamespace(**(vars(f) | dict(id=rid, root=root, base=root + "/knowledge")))


def coding(origin, **overrides):
    return dict(
        kind="coding",
        title="共享分类",
        statement="同一来源行内同类时记为 Y，无依据记为 ?。",
        table=dict(
            unit="language",
            key=["language"],
            fields={"language": "原始键", "category": "共享类别", "why": "判读来源"},
            unknown={"category": ["?"]},
            origin=origin,
            **overrides,
        ),
    )


def run(f, script, files, **kwargs):
    command = code.CodeCommand(
        operation_id=uuid4().hex,
        title="分类",
        language="python",
        code=script,
        files=files,
        **kwargs,
    )
    return code.execute(f.service, f.owner, f.id, command)


def read(f, item):
    return ok(f.a.get(f.base + "/editions/" + item["id"]))


LEFT = "language,id\nM,1\nX,2\n"
RIGHT = "id,tag\n1,kin\n1,body\n2,kin\n"
SCRIPT = """import json, csv

with open("files/links.csv") as src:
    unit = list(csv.DictReader(src))
with open("files/labels.csv") as src:
    raw = list(csv.DictReader(src))
with open("outputs/groups.csv", "w") as dest:
    w = csv.writer(dest)
    w.writerow(["language", "category", "why", "link", "labels"])
    for index, r in enumerate(unit):
        positions = [i for i, k in enumerate(raw) if k["id"] == r["id"]]
        labels = {raw[i]["tag"] for i in positions}
        w.writerow(
            [
                r["language"],
                "Y" if {"kin", "body"} <= labels else "?",
                r["id"],
                index,
                json.dumps(positions),
            ]
        )
"""


def make_run(f):
    left = upload(f, LEFT, "links.csv")
    right = upload(f, RIGHT, "labels.csv")
    files = [
        dict(name=name, kind="upload", file_id=obj["id"])
        for name, obj in (("links.csv", left), ("labels.csv", right))
    ]
    result = run(
        f,
        SCRIPT,
        files,
        science_choices=dict(
            estimand="共享类别",
            sample_selection="语言",
            weighting="各行等权",
            method="按原表键连接",
            calculation_inputs=[
                dict(name=f["name"], output="groups.csv", source_rows_column=key)
                for f, key in zip(files, ["link", "labels"], strict=True)
            ],
        ),
    )
    assert result.status == "succeeded", (result.error, result.stderr)
    (item,) = save(f, coding(dict(kind="artifact", run_id=result.id, artifact_name="groups.csv")))
    return item, result


def command(question, edition, previous=None, purpose="比较分组", change="exception"):
    return op(
        decision=dict(
            kind="knowledge",
            question_id=question["id"],
            purpose=purpose,
            expected_question_version=question["version"],
            edition_id=edition["id"] if edition else None,
            previous_id=previous and previous["id"],
            change=change,
        ),
        reason="仅调整存疑的一条记录，其他判读不变。",
    )


def question(f, title):
    return add_question(f.a, f.root, {"kind": "question", "text": title})


def baseline(f):
    return save(
        f,
        coding(
            dict(
                kind="manual",
                records=[dict(language=str(i), category="Y", why="A") for i in range(4)],
            )
        ),
    )[0]


def amend(f, old, adjustments):
    return save(f, coding(dict(kind="edition", id=old["id"], adjustments=adjustments)))[0]


def note(f):
    source = upload(f, "language,tag,restricted\nM,kin,unselected-cell\nT,body,also-private\n")
    t = dict(kind="upload", id=source["id"], row_indices=[0], column="tag")
    (item,) = save(f, entry(t, statement="entry-note", scope="scope-note"))
    return item


SECRET = "unpublished-observation-tq78p"


def lend(f):
    local, criterion = save(
        f,
        coding(
            dict(
                kind="manual",
                records=[
                    dict(language="1", category="?", why="unclear"),
                    dict(language="2", category="Y", why=SECRET),
                ],
            )
        ),
        dict(kind="criterion", statement="判定 " + SECRET, title="同类"),
    )
    return ok(
        f.a.post(
            f.base + "/retain",
            json=op(entries=[dict(id=item["id"], include="note") for item in (local, criterion)]),
        )
    )
