"""A single frozen sample can contribute under different rules to one derived table."""

import csv
import io
import json
from math import fsum
from zipfile import ZipFile

import pytest

from grammosaic.research.code_inputs import ChartMembersInput, resolve_files
from grammosaic.research.code_views import read_view
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import saved_sample, setup_study
from tests.fixtures.inquiry import ok
from tests.fixtures.workspace import op

SCRIPT = """import csv, json
from math import fsum
with open("outputs/detail.csv", "w") as a, open("outputs/rates.csv", "w") as b:
    detail, rate = csv.writer(a).writerow, csv.writer(b).writerow
    detail(["language", "society", "weight", "pairs", "equal"])
    rate(["scheme", "fraction", "numerator", "denominator"])
    j = 0
    for k, name in enumerate(("pairs", "equal")):
        sample = json.load(open("files/"+name))
        included = set(sample["numerator_indices"])
        denominator, numerator = [], []
        for i in reversed(sample["denominator_indices"]):
            row = sample["members"][i]
            links = ["[]", "[]"]
            links[k] = i
            detail([row["language_key"], row["society_key"], row["weight"], *links])
            denominator.append((j, row["weight"]))
            if i in included:
                numerator.append((j, row["weight"]))
            j += 1
        total = lambda rows: fsum(w for _,w in rows)
        ids = lambda rows: json.dumps([i for i,_ in rows])
        rate([name, total(numerator)/total(denominator), ids(numerator), ids(denominator)])
links = [dict(source_rows_column=c, member_role=c, member_unit="配对",
              language_key_column="language", society_key_column="society")
         for c in ("numerator", "denominator")]
view = dict(title="按配对和按语言计权", chart=dict(kind="bar", x="scheme", y="fraction",
            source=dict(artifact_name="rates.csv"), member_links=links))
json.dump(view, open("outputs/rates.view.json","w"))
with open("outputs/mixed.csv","w") as out:
    csv.writer(out).writerows([["fraction","none","broken"],
                               [total(numerator)/total(denominator),"[]","?"]])
"""


def test_same_pairs_two_weights_survive_chart_and_remounted_export(foundation_app, tmp_path):
    client, service = foundation_app
    x, g = "grambank:GB043", "dplace:EA076"
    _, owner, study, ref = saved_sample(foundation_app, [x, g])
    root = f"/api/researches/{study}"
    ctx = service, owner, study
    position = dict(
        sample_ref=ref, column_ids=[g, x], cell=["EA076-1", "GB043-1"], metric="row_proportion"
    )
    rules = {"pairs": "members", "equal": "equal_language"}
    reads = {}
    for name, rule in rules.items():
        query = dict(**position, weighting=rule, view="members", member_scope="denominator")
        reads[name] = ok(client.post(root + "/samples/read", json=dict(query, limit=1000)))
    assert reads["pairs"]["member_indices"] == reads["equal"]["member_indices"]
    assert reads["pairs"]["in_cell"] == reads["equal"]["in_cell"]
    assert len(reads["pairs"]["members"]) == 85 and sum(reads["pairs"]["in_cell"]) == 29
    assert reads["pairs"]["selected_cell"]["row_total"] == 85
    assert reads["equal"]["selected_cell"]["row_total"] == pytest.approx(2743 / 60)

    def execute(code, files, uses):
        result = ok(
            client.post(
                root + "/code-runs",
                json=op(
                    title="对比计权",
                    language="python",
                    files=files,
                    code=code,
                    science_choices=dict(
                        estimand="同一组配对上的比例",
                        sample_selection="所选行的全体配对",
                        weighting="分别按配对和语言等权",
                        method="加总分子与分母",
                        calculation_inputs=uses,
                    ),
                ),
            )
        )
        assert result["status"] == "succeeded", result.get("error")
        return result["id"]

    first = execute(
        SCRIPT,
        [dict(kind="common_sample", name=n, weighting=r, **position) for n, r in rules.items()],
        [dict(name=n, output="detail.csv", source_rows_column=n) for n in rules]
        + [
            dict(name="outputs/detail.csv", output="rates.csv", source_rows_column=c)
            for c in ("numerator", "denominator")
        ]
        + [dict(name=n, output="mixed.csv", source_rows_column="none") for n in rules]
        + [
            dict(name="pairs", output="mixed.csv", source_rows_column="broken"),
            dict(name="equal", output="mixed.csv"),
        ],
    )
    chart = "rates.view.json"
    view = read_view(*ctx, first, chart)
    assert [float(row[1]) for row in view.rows] == pytest.approx(
        [data["selected_cell"]["row_proportion"] for data in reads.values()]
    )

    for i, data in enumerate(reads.values()):
        item = ChartMembersInput(
            kind="chart_members",
            run_id=first,
            artifact_name=chart,
            name="check.json",
            selection_ids=[f"row:{i}"],
        )
        folder = tmp_path / str(i)
        resolve_files(*ctx, [item], folder)
        (table,) = json.loads((folder / item.name).read_text())["tables"]
        selected = table["rows"]
        assert len(selected) == len(data["members"])
        for row, original, hit in zip(
            reversed(selected), data["members"], data["in_cell"], strict=True
        ):
            assert row["values"][:2] == [original["language_key"], original["society_key"]]
            assert float(row["values"][2]) == original["weight"]
            roles = {use["member_role"] for use in row["memberships"]}
            assert roles == ({"numerator", "denominator"} if hit else {"denominator"})

    # Both readings produced the file. The first remounted row only uses one of them.
    last = execute(
        """import csv
first, second = csv.DictReader(open("files/both"))
assert (first["scheme"], second["scheme"]) == ("equal", "pairs")
with open("outputs/selected.csv","w") as out:
    delta = float(first["fraction"]) - float(second["fraction"])
    csv.writer(out).writerows([["fraction","positions","also"],
                               [first["fraction"],0,"[]"], [delta,"[0,1]",0]])
with open("outputs/unknown.csv","w") as out:
    csv.writer(out).writerows([["fraction","none","broken"], [first["fraction"],"[]","?"]])
""",
        [
            dict(
                kind="artifact",
                name="both",
                run_id=first,
                artifact_name="rates.csv",
                row_indices=[1, 0],
            )
        ],
        [
            dict(name="both", output="selected.csv", source_rows_column=c)
            for c in ("positions", "also")
        ]
        + [
            dict(name="both", output="unknown.csv", source_rows_column=c)
            for c in ("none", "broken")
        ],
    )
    runs = {r["run_id"]: r["inputs"] for r in ok(client.get(root + "/materials/uses"))["runs"]}
    (source,) = runs[last]
    assert source.get("weighting") is None and source.get("sample_reading") is None
    assert source["origins"] == [dict(run_id=first, name=n) for n in rules]
    assert {i["name"]: i["weighting"] for i in runs[first] if not i.get("source")} == rules

    def export(name, run=last):
        response = client.get(f"{root}/code-runs/{run}/export/{name}.csv")
        response.raise_for_status()
        with ZipFile(io.BytesIO(response.content)) as archive:
            result = next(
                csv.DictReader(io.StringIO(archive.read("table.csv").decode("utf-8-sig")))
            )
            assert float(result["fraction"]) == pytest.approx(float(view.rows[1][1]))
            return list(
                csv.DictReader(io.StringIO(archive.read("sources.csv").decode("utf-8-sig")))
            )

    records = export("selected")
    assert [
        (r["output_row_index"], r["source_row_index"]) for r in records if r["kind"] == "artifact"
    ] == [("0", "1"), ("1", "1"), ("1", "0")]
    first_row = [
        r for r in records if r["kind"] == "common_sample" and r["output_row_index"] == "0"
    ]
    assert {r["input_name"] for r in first_row if r["relation"] == "empty"} == {"pairs"}
    delta_rows = [
        r for r in records if r["kind"] == "common_sample" and r["output_row_index"] == "1"
    ]
    assert {r["relation"] for r in delta_rows} == {"output_row"}
    assert {r["input_name"] for r in delta_rows} == {"pairs", "equal"}
    assert len(delta_rows) == 2 * 85 * 2  # two inputs, 85 members, two measurements
    assert {r["relation"] for r in export("unknown")} == {"unresolved"}
    assert {(r["input_name"], r["relation"]) for r in export("mixed", first)} == {
        ("pairs", "unresolved"),
        ("equal", "declared"),
    }
    members = [r for r in first_row if r["column_id"] == x]
    assert {r["input_name"] for r in members} == {"equal"}
    assert len(members) == len(reads["equal"]["members"])
    assert fsum(float(row["weight"]) for row in members) == pytest.approx(2743 / 60)
    expected = dict(zip(reads["equal"]["member_indices"], reads["equal"]["members"], strict=True))
    for row in members:
        original = expected[int(row["input_row_index"])]
        assert row["sample_ref"] == ref
        assert row["language_key"] == original["language_key"]
        assert row["society_key"] == original["society_key"]
        assert row["observation_id"] == original["observation_ids"][x]
        assert float(row["weight"]) == original["weight"]


def test_fixed_and_reselected_lists_keep_separate_denominators(foundation_app):
    client, service = foundation_app
    columns = ["wals:81A", "wals:81B"]
    _, root, _, materials = setup_study(client, service, columns)
    a, b = [materials[k]["id"] for k in columns]

    def explore(variables, **kwargs):
        return ok(client.post(root + "/exploration/read", json=dict(variables=variables, **kwargs)))

    def keys(ref):
        data = ok(
            client.post(
                root + "/samples/read", json=dict(view="members", sample_ref=ref, limit=1000)
            )
        )
        return {r["language_key"] for r in data["members"]}

    old_ref = explore([a, b])["descriptive"]["sample_ref"]
    original = keys(old_ref)
    assert len(original) == 67
    base = root + "/member-lists"
    rule = dict(sample_ref=old_ref, audit=dict(base="joint"))
    fixed = ok(client.post(base, json=dict(title="有两种语序细分的语言", rule=rule)))
    fixed_ref = fixed["summary"]["ref"]
    assert fixed["summary"]["count"] == 67
    ok(
        client.post(
            root + "/materials/categories", json=op(material_id=b, included_codes=["81B-1"])
        )
    )
    new_ref = explore([b, a])["descriptive"]["sample_ref"]
    reselected = ok(client.post(base + "/reapply", json=dict(ref=fixed_ref, sample_ref=new_ref)))
    assert reselected["summary"]["count"] == 29
    assert reselected["summary"]["parent_ref"] == fixed_ref
    assert not reselected["added"]
    current = keys(new_ref)
    assert len(current) == 29 and current < original
    assert {m["language_keys"][0] for m in reselected["removed"]} == original - current
    assert keys(old_ref) == original
    for version, members in [(fixed_ref, original), (reselected["summary"]["ref"], current)]:
        single = explore([a], member_list_ref=version)
        assert single["member_list"]["matched"] == len(members)
        assert keys(single["descriptive"]["sample_ref"]) == members
        both = explore([a, b], member_list_ref=version)
        assert both["member_list"]["matched"] == len(members)
        assert keys(both["descriptive"]["sample_ref"]) == current
