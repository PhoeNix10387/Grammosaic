"""Approving a rule never turns a check of two examples into a census."""

from tests.fixtures.knowledge import ok, save, study, upload  # noqa: F401
from tests.fixtures.workspace import op


def test_approval_is_not_a_census_or_inherited_by_a_different_rule(study):  # noqa: F811
    f = study
    file = upload(f, "id,label\na,kin\nb,nuclear_kin\nc,blood_kin\nd,kin\n")
    draft = dict(
        kind="criterion",
        title="亲属标签",
        statement="包括两种窄义标签。",
        protocol=dict(
            unit="同一语言的同一名词类别",
            comparable_when="两域有记载",
            undecided_when="未同时记录两域",
            exceptions=["不对整列替换标点"],
        ),
        sources=[
            dict(target=dict(kind="upload", id=file["id"], row_indices=[i], column="label"))
            for i in range(4)
        ],
    )
    (item,) = save(f, draft)
    identity = item["id"]

    def read(i=identity):
        return ok(f.a.get(f.base + "/editions/" + i))

    assert read()["review"] == dict(rule_accepted=False, checked_rows=[], checked_sources=[])

    def check(entries):
        return f.a.post(
            f.base + "/review", json=op(entries=[dict(id=identity, **e) for e in entries])
        )

    assert check([dict(accept_rule=True), dict(source_indices=[4])]).status_code == 400
    assert not read()["review"]["rule_accepted"]
    assert check([dict(row_indices=[0])]).status_code == 400
    command = op(
        entries=[dict(id=identity, accept_rule=True), dict(id=identity, source_indices=[1, 2, 2])]
    )
    for _ in range(2):
        (item,) = ok(f.a.post(f.base + "/review", json=command))["items"]
        assert item == dict(
            id=identity, rule_accepted=True, checked_rows=[], checked_sources=[1, 2]
        )
    (kept,) = ok(f.a.post(f.base + "/retain", json=op(entries=[dict(id=identity, include="note")])))
    (revision,) = save(f, {**draft, "statement": "只取 kin。", "revises": identity})
    assert read(revision["id"])["review"] == dict(
        rule_accepted=False, checked_rows=[], checked_sources=[]
    )
    assert read()["review"] == read(kept["id"])["review"]
    ok(check([dict(source_indices=[2], undo=True)]))
    assert read()["review"]["checked_sources"] == [1]
    assert read(kept["id"])["review"]["checked_sources"] == [1, 2]
