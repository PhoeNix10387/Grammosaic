"""Reopen the selected table and its coordinates without any live thread or resolver."""
# ruff: noqa: F401,F811

import csv
import hashlib
import io
import json
from types import SimpleNamespace
from zipfile import ZipFile

from grammosaic.research import code, common_samples
from grammosaic.research.files import read_content
from tests.fixtures.foundation import foundation_app, saved_sample
from tests.fixtures.inquiry import decide
from tests.fixtures.knowledge import ok, receipt, run, study, upload
from tests.fixtures.workspace import op


def choices(*inputs):
    return dict(
        estimand="逐行记录",
        sample_selection="实际输入行",
        weighting="逐行等权",
        method="按记录核对",
        calculation_inputs=inputs,
    )


def reopen(response):
    assert response.status_code == 200, response.text[:500]
    assert response.headers["content-type"] == "application/zip"
    assert "no-store" in response.headers["cache-control"]
    assert "attachment" in response.headers["content-disposition"]
    with ZipFile(io.BytesIO(response.content)) as zipped:
        files = {name: zipped.read(name) for name in zipped.namelist()}
    assert set(files) == {"table.csv", "sources.csv", "manifest.json", "README.txt", "SHA256SUMS"}
    manifest = json.loads(files["manifest.json"])
    for line in files["SHA256SUMS"].decode().splitlines():
        digest, name = line.split("  ")
        assert hashlib.sha256(files[name]).hexdigest() == digest
        if name in manifest["files"]:
            assert manifest["files"][name] == dict(sha256=digest, bytes=len(files[name]))
    assert files["sources.csv"].startswith(b"\xef\xbb\xbf")
    sources = csv.DictReader(io.StringIO(files["sources.csv"].decode("utf-8-sig")))
    return files, manifest, list(sources)


def test_export_observed_inputs_keeps_native_positions_and_respects_selection(study):
    f = study
    ref = "result:" + "f" * 64

    def observation(number):
        return {
            "observation_id": f"attested-{number}",
            "source_location": {
                "source": {"source": "wals", "version": "sample-edition"},
                "table": "observations",
                "ordinal": number,
                "path": ["value_raw"],
            },
            "raw_value": "1",
            "raw_code": "55A-1",
            "raw_record": {"value_raw": "1", "code_id": "55A-1"},
        }

    items = [
        {"measurement_id": "wals:55A", "observations": [observation(17607)]},
        {"measurement_id": "wals:81A", "observations": [observation(49), observation(7)]},
        {"measurement_id": "wals:87A", "observations": []},
    ]
    del items[1]["observations"][0]["raw_record"]
    receipt(f, dict(
        research_id=f.id,
        tool="data.connections",
        status="ok",
        result_ref=ref,
        data={"value": {"kind": "object_features", "items": items}},
    ))
    refs = []
    inputs = {}

    def add(name, suffix, value):
        pointer = "/data/value/items" + suffix
        refs.append(dict(
            name=name,
            reference=ref + "#" + pointer,
            tool="data.connections",
            locations=[dict(kind="observation", id=ref, pointer=pointer)],
        ))
        inputs[name] = value

    add("all", "", items)
    add("single", "/0", items[0])
    add("subset", "/1/observations", items[1]["observations"])
    add("cell", "/1/observations/1/raw_record/code_id", "55A-1")
    add("native", "/0/observations/0/raw_code", "55A-1")
    add("unbound", "/1/observations/0/raw_code", "55A-1")
    add("absent", "/2", items[2])
    add("meta", "/0/measurement_id", "wals:55A")
    result = run(
        f,
        r"open('outputs/test.csv','w').write('group,n\nall,3\n')",
        [],
        inputs=inputs,
        source_refs=refs,
    )
    assert result.status == "succeeded", result.error
    path = f.root + "/code-runs/" + result.id + "/export/test.csv"
    files, _, rows = reopen(f.a.get(path))
    assert ref.encode() not in files["sources.csv"]
    assert not any(row["output_row_index"] for row in rows)
    for key, positions in (
        ("all", [17607, 49, 7]),
        ("single", [17607]),
        ("subset", [49, 7]),
        ("cell", [7]),
        ("native", [17607]),
        ("unbound", [49]),
    ):
        selected = [row for row in rows if row["input_name"] == key and row["ordinal"]]
        assert [int(r["ordinal"]) for r in selected] == positions
        for row in selected:
            assert row["relation"] == "available"
            assert row["source"] == "wals" and row["version"] == "sample-edition"
            assert row["table"] == "observations"
            assert row["record_id"] == "attested-" + row["ordinal"]
            if key in ("cell", "native"):
                assert json.loads(row["locator"])["field"] == "code_id"
            elif key == "unbound":
                assert "field" not in json.loads(row["locator"])
    for key in ("absent", "meta"):
        remaining = [row for row in rows if row["input_name"] == key]
        assert len(remaining) == 1 and remaining[0]["relation"] == "unresolved"
        assert not remaining[0]["ordinal"]


def test_saved_measurement_inputs_preserve_the_definition_version_without_guessing(study):
    f = study
    ref = "result:" + "c" * 64
    items = [
        dict(
            measurement=dict(id=identity, sha256="a" * 64),
            definition=dict(id=identity, name="Gender"),
            measurement_ref=dict(id=identity, digest=digest * 64),
            interpretations=[dict(id="my-rule")],
        )
        for identity, digest in [("wals:31A", "d"), ("grambank:GB051", "e")]
    ]
    receipt(f, dict(research_id=f.id, tool="variables.read", status="ok",
                    result_ref=ref, data={"items": items}))
    refs = []
    inputs = {}
    for name, suffix, value in [
        ("both", "", items), ("one", "/1", items[1]),
        ("definition", "/0/definition/name", "Gender"),
        ("other", "/0/interpretations/0", items[0]["interpretations"][0]),
    ]:
        pointer = "/data/items" + suffix
        refs.append(dict(
            name=name, reference=ref + "#" + pointer, tool="variables.read",
            locations=[dict(kind="measurement", id=ref, pointer=pointer)],
        ))
        inputs[name] = value
    result = run(f, r"open('outputs/test.csv','w').write('group,n\nall,2\n')", [],
                 inputs=inputs, source_refs=refs)
    assert result.status == "succeeded", result.error
    files, _, rows = reopen(f.a.get(f.root + "/code-runs/" + result.id + "/export/test.csv"))
    assert ref.encode() not in files["sources.csv"]
    assert [(r["input_name"], r["source"], r["version"]) for r in rows
            if r["relation"] == "available"] == [
        ("both", "wals:31A", "d" * 64),
        ("both", "grambank:GB051", "e" * 64),
        ("one", "grambank:GB051", "e" * 64),
        ("definition", "wals:31A", "d" * 64),
    ]
    assert [r["input_name"] for r in rows if r["relation"] == "unresolved"] == ["other"]
    assert not any(r["output_row_index"] for r in rows)
    assert [json.loads(r["locator"])["pointer"] for r in rows if r["relation"] == "available"] == [
        "/data/items/0/definition", "/data/items/1/definition",
        "/data/items/1/definition", "/data/items/0/definition/name",
    ]


def test_saved_reading_keeps_adoption_and_definition_separate():
    from grammosaic.research.knowledge.sources import _available_definitions

    reading = dict(
        measurement={"id": "wals:31A", "name": "Gender"},
        measurement_ref={"id": "wals:31A", "digest": "e" * 64},
        adopted=True,
    )
    saved = dict(tool="measurement.read", data={"value": reading})
    selected = list(_available_definitions(saved, "/data/value"))
    assert selected == [
        {"type": "measurement", "source": "wals:31A",
         "version": "e" * 64, "pointer": "/data/value/measurement"}
    ]
    assert not list(_available_definitions(saved, "/data/value/adopted"))
    for broken in (None, {"id": "wals:31A"}, {"id": "grambank:GB051", "digest": "e" * 64}):
        reading["measurement_ref"] = broken
        assert list(_available_definitions(saved, "/data/value")) == [None]


def test_artifacts_flag_local_links_without_rewriting_or_making_guesses(study):
    original = (
        "id,note\n1,[see](E8.row3) and [also](H2.table1.row7)\n"
        "2,E5#/data/value/items\n"
    )
    result = run(study, (
        f"open('outputs/detail.CSV','w',encoding='utf-8-sig').write({original!r})\n"
        "open('outputs/code.csv','w').write('code,source\\nE3,E3.row3\\n"
        "E5,[paper](https://example.org/E5)\\n')\n"
        "open('outputs/data.txt','w').write('[link](E9.row3)')\n"
        "open('outputs/other.csv','wb').write(b'\\xff](E1.row1)')"
    ), [])
    assert result.status == "succeeded"
    files = {item.name: item for item in result.artifacts}
    assert files["detail.CSV"].session_link_count == 3
    assert not any(files[k].session_link_count for k in ("code.csv", "data.txt", "other.csv"))
    url = study.root + "/code-runs/" + result.id + "/files/detail.CSV"
    assert study.a.get(url).content == original.encode("utf-8-sig")


def test_download_preserves_csv_and_coordinates_without_the_thread(study):
    f = study
    original = upload(f, "code,name\n01,private-1\n02,private-2\n03,private-3\n", "=表格.csv")
    passage = ok(
        f.a.post(
            f.root + "/files",
            params=op(filename="文章.txt", purpose="literature"),
            content="开头和所选段落以及不导出的文字。".encode(),
            headers={"Content-Type": "application/octet-stream"},
        )
    )
    selected = read_content(f.service, f.owner, f.id, passage["id"])
    ref = "result:" + "a" * 64
    receipt(
        f,
        dict(
            research_id=f.id,
            tool="research.files",
            status="ok",
            result_ref=ref,
            data={"value": selected},
        ),
    )
    pointer = "/data/value/text/@3:7"
    addresses = [dict(kind="passage", id=ref, pointer=pointer)]
    script = """import csv
with open('files/raw', encoding='utf-8') as src:
    data = list(csv.DictReader(src))
with open('outputs/sources.csv', 'w', encoding='utf-8-sig') as dest:
    w = csv.writer(dest).writerow
    w(['编号','出处','原行'])
    w([data[2]['code'],'[原始记录](E6#/data/value/items)','[2,0]'])
    w([data[0]['code'],'=1+1','0'])
    w(['其他','直接录入','[]'])
open('outputs/data.json','w').write('{}')
"""
    output = "sources.csv"
    result = run(
        f,
        script,
        [dict(name="raw", kind="upload", file_id=original["id"])],
        inputs={"quote": "所选段落", "unused": "not-for-export"},
        source_refs=[
            dict(
                name="quote",
                reference=ref + "#" + pointer,
                tool="research.files",
                locations=addresses,
            )
        ],
        science_choices=choices(dict(name="raw", output=output, source_rows_column="原行")),
    )
    assert result.status == "succeeded", (result.error, result.stderr)
    url = f.root + "/code-runs/" + result.id
    path = url + "/export/" + output
    raw = f.a.get(url + "/files/" + output).content
    assert raw.startswith(b"\xef\xbb\xbf")
    assert b"E6#" in raw and b"=1+1" in raw
    response = f.a.get(path)
    files, manifest, rows = reopen(response)
    assert files["table.csv"] == raw
    assert manifest["artifact"]["name"] == output
    assert manifest["artifact"]["sha256"] == hashlib.sha256(raw).hexdigest()
    assert response.content == f.a.get(path).content
    assert f.a.get(url + "/files/" + output).content == raw
    members = [r for r in rows if r["input_name"] == "raw"]
    assert [(r["relation"], r["output_row_index"], r["source_row_index"]) for r in members] == [
        ("output_row", "0", "2"),
        ("output_row", "0", "0"),
        ("output_row", "1", "0"),
        ("empty", "2", ""),
    ]
    assert {r["source"] for r in members} == {"'=表格.csv"}
    assert {r["version"] for r in members} == {original["sha256"]}
    (article,) = [r for r in rows if r["input_name"] == "quote"]
    assert article["relation"] == "available" and not article["output_row_index"]
    assert article["source"] == "文章.txt" and article["version"] == passage["sha256"]
    assert json.loads(article["locator"])["pointer"] == pointer
    assert "离线不能凭它定位原件" in files["README.txt"].decode()
    for hidden in ("private-1", "not-for-export", "不导出的文字", "所选段落", script, ref, f.owner):
        assert hidden.encode() not in b"".join(files.values())
    assert f.b.get(path).status_code == 404
    assert f.a.get(url + "/export/data.json").status_code == 400
    assert f.a.get(url + "/export/missing.csv").status_code == 404
    file, _ = code.read_artifact(f.service, f.owner, f.id, result.id, output)
    file.chmod(0o600)
    file.write_bytes(raw + b"changed")
    assert f.a.get(path).status_code == 409


def test_offline_public_and_frozen_member_positions_do_not_depend_on_labels(foundation_app):
    client, service = foundation_app
    _, owner, identity, ref = saved_sample(foundation_app, ["grambank:GB079", "dplace:SCCS787"])
    f = SimpleNamespace(service=service, owner=owner, id=identity)
    keys = ["55A-eng", "55A-ind", "55A-ger", "55A-tur", "55A-jpn", "55A-mnd"]
    tables = [
        dict(
            name="wals",
            kind="source_table",
            source="wals",
            table="observations",
            columns=["observation_id"],
            record_ids=keys,
        ),
        dict(
            name="pairs",
            kind="common_sample",
            sample_ref=ref + "/exact_glottocode",
            weighting="equal_language",
        ),
    ]
    script = """import csv,json
with open('outputs/detail.csv','w') as dest:
    w = csv.writer(dest).writerow
    w(['key'])
    for raw in json.load(open('files/wals'))['rows']:
        w([raw['source_id']])
    for member in json.load(open('files/pairs'))['members']:
        w([member['society_key']])
"""
    result = run(
        f,
        script,
        tables,
        science_choices=choices(*(dict(name=item["name"], output="detail.csv") for item in tables)),
    )
    assert result.status == "succeeded", (result.error, result.stderr)
    url = f"/api/researches/{identity}/code-runs/{result.id}/export/detail.csv"
    files, manifest, rows = reopen(client.get(url))
    assert {r["relation"] for r in rows} == {"declared"}
    assert not any(r["output_row_index"] for r in rows)
    public = [r for r in rows if r["input_name"] == "wals"]
    assert len(public) == len(keys) and {r["record_id"] for r in public} == set(keys)
    for row in public:
        native = code.read_bound_input(
            service, result, "wals", pointer="/rows/" + row["input_row_index"]
        )["source_address"]
        assert (row["source"], row["version"], row["table"]) == (
            "wals",
            native["version"],
            "observations",
        )
        assert int(row["ordinal"]) == native["ordinal"] and row["record_id"] == native["record"]
    frozen = common_samples.materialize(service, owner, identity, ref)
    subset = [
        i for i, m in enumerate(frozen["members"]) if m["qualification"] == "exact_glottocode"
    ]
    assert len(subset) < len(frozen["members"])
    assert manifest["samples"][0]["matching"]["table_ref"] == frozen["matching"]["table_ref"]
    pairs = [r for r in rows if r["input_name"] == "pairs"]
    assert len(pairs) == len(subset) * 2
    assert any(r["input_row_index"] != r["parent_index"] for r in pairs)
    for row in pairs:
        i = int(row["parent_index"])
        assert subset[int(row["input_row_index"])] == i
        member = frozen["members"][i]
        col = row["column_id"]
        assert row["qualification"] == "exact_glottocode"
        assert row["language_key"] == member["language_key"]
        assert row["society_key"] == member["society_key"]
        assert row["object_key"] == member["object_keys"][col]
        assert row["observation_id"] == member["observation_ids"][col]
        assert int(row["source_position"]) == member["source_positions"][col]
    for row in pairs[:2]:
        member = frozen["members"][int(row["parent_index"])]
        original = common_samples.member_sources(service, owner, identity, ref, member)[
            row["column_id"]
        ]
        assert int(row["ordinal"]) == original["location"]["ordinal"]
        assert row["version"] == original["source"]["version"]
    assert b"raw_code" not in b"".join(files.values())


def test_selected_originals_sibling_tables_and_unknown_positions(study):
    f = study
    initial = run(f, "open('outputs/rows.csv','w').write('id\\n01\\n02\\n03\\n')", [])
    assert initial.status == "succeeded"
    mount = dict(
        kind="artifact",
        run_id=initial.id,
        artifact_name="rows.csv",
        row_indices=[2, 0],
        name="copy.csv",
    )
    script = """import csv
with open("files/copy.csv") as src:
    rows = list(csv.DictReader(src))
with open("outputs/rows.csv", "w") as out:
    w=csv.writer(out).writerow
    w(["id", "idx"])
    for i in (1,0):
        w([rows[i]["id"], i])
open("outputs/total.csv","w").write('n,idx\\n2,"[1,0]"\\n')
open("outputs/mistake.csv","w").write("idx\\n1024\\n")
open("outputs/subset.csv","w").write("id\\n"+rows[1]["id"]+"\\n")
"""
    rerun = run(
        f,
        script,
        [mount],
        science_choices=choices(
            dict(name="copy.csv", output="rows.csv", source_rows_column="idx"),
            dict(name="outputs/rows.csv", output="total.csv", source_rows_column="idx"),
            dict(name="copy.csv", output="mistake.csv", source_rows_column="idx"),
            dict(name="copy.csv", output="subset.csv", row_indices=[1]),
        ),
    )
    assert rerun.status == "succeeded", (rerun.error, rerun.stderr)

    def export(run, output):
        return reopen(f.a.get(f.root + "/code-runs/" + run.id + "/export/" + output))

    _, original, absent = export(initial, "rows.csv")
    assert not absent
    _, detail, links = export(rerun, "rows.csv")
    assert [
        (r["output_row_index"], r["input_row_index"], r["source_row_index"]) for r in links
    ] == [
        ("0", "1", "0"),
        ("1", "0", "2"),
    ]
    for link in links:
        assert link["source"] == "rows.csv" and link["version"] == original["artifact"]["sha256"]
        assert json.loads(link["locator"])["execution"] == original["artifact"]["execution"]
    _, _, grouped = export(rerun, "total.csv")
    sibling = [r for r in grouped if r["relation"] == "output_row"]
    assert [r["source_row_index"] for r in sibling] == ["1", "0"]
    assert all(r["version"] == detail["artifact"]["sha256"] for r in sibling)
    assert all(
        json.loads(r["locator"])["execution"] == detail["artifact"]["execution"] for r in sibling
    )
    _, _, (subset,) = export(rerun, "subset.csv")
    assert subset["relation"] == "declared" and subset["source_row_index"] == "0"
    _, _, (unknown,) = export(rerun, "mistake.csv")
    assert unknown["relation"] == "unresolved" and not unknown["source_row_index"]


def test_explicit_member_links_use_mounted_positions_for_filtered_and_nested_tables(foundation_app):
    client, service = foundation_app
    _, owner, identity, ref = saved_sample(foundation_app, ["grambank:GB079", "dplace:SCCS787"])
    f = SimpleNamespace(service=service, owner=owner, id=identity)
    root = f"/api/researches/{identity}"
    full = common_samples.materialize(service, owner, identity, ref)
    exact = [i for i, m in enumerate(full["members"]) if m["qualification"] == "exact_glottocode"]
    assert len(exact) > 24 and exact[-1] != len(exact) - 1
    restricted = ref + "/exact_glottocode"
    mount = dict(
        name="pairs", kind="common_sample", sample_ref=restricted, weighting="equal_language"
    )
    script = """import csv,json
members = json.load(open("files/pairs"))["members"]
def save(name, groups):
    with open("outputs/"+name+".csv","w") as out:
        w=csv.writer(out).writerow
        w(["n","rows"])
        for group in groups:
            w([len(group),json.dumps(group)])
save("detail",[[len(members)-1],[1,0],[]])
save("summary",[[1,0]])
save("bulk",[list(reversed(range(24)))])
save("invalid",[[len(members)]])
save("unlinked",[[1,0]])
"""
    uses = [
        dict(name="pairs", output=n + ".csv", source_rows_column="rows")
        for n in ("detail", "bulk", "invalid")
    ]
    uses.append(dict(name="outputs/detail.csv", output="summary.csv", source_rows_column="rows"))
    uses.append(dict(name="pairs", output="unlinked.csv"))
    result = run(f, script, [mount], science_choices=choices(*uses))
    assert result.status == "succeeded", (result.error, result.stderr)
    assert {a.name for a in result.artifacts if a.unresolved_row_links} == {"invalid.csv"}

    def trace(target, offset=0):
        return ok(
            client.post(root + "/evidence/trace", json=target, params={"member_offset": offset})
        )

    def target(name, index):
        return dict(kind="code", id=result.id, artifact_name=name + ".csv", row_indices=[index])

    def links(page):
        return [
            link["target"]
            for link in page["inputs"]
            if link["role"] == "declared"
            and link["label"] == "pairs"
            and link["target"]["sample_reading"].get("member_index") is not None
        ]

    last = len(exact) - 1
    selected = trace(target("detail", 0))
    (address,) = links(selected)
    assert address["id"] == restricted
    assert address["sample_reading"]["member_index"] == last
    assert address["sample_reading"]["weighting"] == "equal_language"
    origin = trace(address)
    (member,) = origin["original"]["members"]
    assert member["observation_ids"] == full["members"][exact[-1]]["observation_ids"]
    assert {
        k: v["observation_id"] for k, v in origin["original"]["source_records"].items()
    } == member["observation_ids"]
    assert [
        link["target"]["row_indices"]
        for link in origin["uses"]
        if link["role"] == "declared" and link["target"].get("artifact_name") == "detail.csv"
    ] == [[0]]
    assert trace(target("detail", 2))["member_page"]["total"] == 0
    assert "member_page" not in trace(target("unlinked", 0))
    assert "member_page" not in trace(target("invalid", 0))
    first = trace(target("bulk", 0))
    assert first["member_page"] == {"offset": 0, "total": 24, "next_offset": 20}
    second = trace(target("bulk", 0), 20)
    assert not second["member_page"]["next_offset"]
    assert [v["sample_reading"]["member_index"] for v in links(first) + links(second)] == list(
        reversed(range(24))
    )

    def export(run_id, name):
        _, _, rows = reopen(client.get(f"{root}/code-runs/{run_id}/export/{name}.csv"))
        return [r for r in rows if r["kind"] == "common_sample"]

    direct = export(result.id, "detail")
    assert len(direct) == 7 and direct[-1]["relation"] == "empty"
    assert {r["parent_index"] for r in direct[:-1]} == {str(exact[i]) for i in [last, 0, 1]}
    nested = export(result.id, "summary")
    assert len(nested) == 6 and all(
        r["relation"] == "output_row" and r["output_row_index"] == "0" for r in nested
    )
    assert [int(r["input_row_index"]) for r in nested[::2]] == [1, 0, last]
    assert {r["relation"] for r in export(result.id, "invalid")} == {"unresolved"}
    assert {r["relation"] for r in export(result.id, "unlinked")} == {"declared"}
    other = run(
        f,
        "open('outputs/part.csv','w').write('index\\n1\\n')",
        [
            dict(
                kind="artifact",
                run_id=result.id,
                artifact_name="detail.csv",
                name="filtered",
                row_indices=[1, 0],
            )
        ],
        science_choices=choices(
            dict(name="filtered", output="part.csv", source_rows_column="index")
        ),
    )
    assert other.status == "succeeded"
    mounted = export(other.id, "part")
    assert len(mounted) == 2 and all(int(r["input_row_index"]) == last for r in mounted)
    assert all(int(r["parent_index"]) == exact[-1] and not r["source_row_index"] for r in mounted)


def test_estimate_links_preserve_grouping_and_inherited_weights_in_both_directions(foundation_app):
    client, service = foundation_app
    x, g = "grambank:GB043", "dplace:EA076"
    _, owner, study_id, ref = saved_sample(foundation_app, [x, g])
    root = f"/api/researches/{study_id}"
    f = SimpleNamespace(service=service, owner=owner, id=study_id)
    target = dict(
        outcome_id=x,
        category="GB043-1",
        contrast=dict(column=g, reference="EA076-7", comparison="EA076-1"),
    )
    cases = {
        "within": (ref, "equal_language_within_group", False, "Shoshoni", 1 / 11),
        "union": (ref, "equal_language", False, "Hausa", 0),
        "exact": (ref + "/exact_glottocode", "equal_language", False, "Hausa", 1),
        "retain": (ref + "/exact_glottocode", "equal_language", True, "Hausa", 1 / 4),
    }
    mounts = [
        dict(
            kind="common_sample",
            name=name,
            sample_ref=sample,
            weighting=rule,
            estimate=dict(
                **target,
                retain_parent_weights=retain,
                search="Shoshoni",
                **({"allocation_scope": "compared"} if name == "union" else {}),
            ),
        )
        for name, (sample, rule, retain, _, _) in cases.items()
    ]
    # A highlighted search result does not constrain which mounted rows a script can use.
    script = """import csv, json
from pathlib import Path
for file in Path("files").iterdir():
    rows = json.loads(file.read_text())["members"]
    i = next(i for i, r in enumerate(rows) if (
        r["language_name"] == "Shoshoni" and r["side"] == "comparison"
        if file.name == "within" else r["language_name"] == "Hausa" and r["side"] is None
    ))
    with open("outputs/"+file.name+".csv","w") as out:
        w = csv.writer(out).writerow
        w(["positions"])
        w([i])
        w([json.dumps([*range(20),i])])
        w([0])
"""
    declarations = [
        dict(name=name, output=name + ".csv", source_rows_column="positions") for name in cases
    ]
    result = run(f, script, mounts, science_choices=choices(*declarations))
    assert result.status == "succeeded", (result.error, result.stderr)

    def cell(name, row):
        return dict(kind="code", id=result.id, artifact_name=name + ".csv", row_indices=[row])

    def trace(target, offset=0):
        return ok(
            client.post(root + "/evidence/trace", json=target, params={"member_offset": offset})
        )

    def contributions(page):
        return [
            link["target"]
            for link in page["inputs"]
            if link["role"] == "declared"
            and link["target"]["sample_reading"]["estimate"].get("parent_index") is not None
        ]

    parent = common_samples.materialize(service, owner, study_id, ref)["members"]
    for name, (sample, rule, retain, language, weight) in cases.items():
        (address,) = contributions(trace(cell(name, 0)))
        assert address["id"] == sample and address["sample_reading"]["weighting"] == rule
        spec = address["sample_reading"]["estimate"]
        assert spec["retain_parent_weights"] is retain and not spec.get("search")
        assert spec["part"] == ("comparison" if name == "within" else "other_group")
        view = trace(address)
        (member,) = view["original"]["members"]
        assert (member["language_name"], member["weight"]) == (language, weight)
        assert member["observation_ids"] == parent[spec["parent_index"]]["observation_ids"]
        assert [
            (link["target"]["artifact_name"], link["target"]["row_indices"])
            for link in view["uses"]
            if link["role"] == "declared"
        ] == [(name + ".csv", [0, 1])]
        first = trace(cell(name, 1))
        assert first["member_page"] == {"offset": 0, "total": 21, "next_offset": 20}
        assert len(contributions(first)) == 20
        assert contributions(first)[0]["sample_reading"]["estimate"]["parent_index"] == 0
        assert contributions(trace(cell(name, 1), 20)) == [address]

        _, manifest, rows = reopen(
            client.get(root + "/code-runs/" + result.id + "/export/" + name + ".csv")
        )
        item = next(item for item in manifest["samples"] if item["input_name"] == name)
        assert item["weighting"] == rule
        assert item["estimate"] == dict(
            **target,
            retain_parent_weights=retain,
            allocation_scope="compared" if name == "union" else "sample",
            statistic="proportion",
            direction="comparison_minus_reference",
        )
        selected = [row for row in rows if row["output_row_index"] == "0"]
        assert len(selected) == 2
        assert all(float(row["weight"]) == weight for row in selected)
        assert all(int(row["parent_index"]) == spec["parent_index"] for row in selected)
        if name in {"exact", "retain"}:
            assert all(row["input_row_index"] != row["parent_index"] for row in selected)

    (selected,) = contributions(trace(cell("retain", 0)))
    decide(client, root, "correct_fact", source=selected)
    for name, row in [("retain", 0), ("retain", 1), ("retain", 2), ("exact", 0)]:
        corrections = trace(cell(name, row)).get("corrections", [])
        expected = ["fact"] if name == "retain" and row != 2 else []
        assert [c["kind"] for c in corrections] == expected
