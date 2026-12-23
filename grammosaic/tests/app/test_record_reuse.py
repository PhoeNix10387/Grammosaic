"""Round trips from real sandbox files to one value per verified object."""

import csv
import io
from uuid import uuid4

from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research import code, code_measurements
from tests.fixtures.code_measurement_journey import ok
from tests.fixtures.data.code_foundation import code_foundation as code_foundation
from tests.fixtures.research_journey import journey as journey
from tests.fixtures.workspace import op


def _view(tool, value):
    return compact({"tool": tool, "result_ref": "R1", "status": "ok", "data": {"value": value}})


def _upload(f, name, body):
    return ok(
        f.a.post(
            f.root + "/files",
            params={"filename": name, "purpose": "data", "operation_id": uuid4().hex},
            content=body,
            headers={"Content-Type": "application/octet-stream"},
        )
    )


def _run(f, files, script):
    run = ok(
        f.a.post(
            f.root + "/code-runs",
            json=op(title="Use original records", language="python", files=files, code=script),
        )
    )
    assert run["status"] == "succeeded", run["stderr"]
    return run


def _material(f, endpoint, name):
    result = ok(f.a.post(endpoint, json={"name": name + ".measurement.json"}))
    return next(m for m in result["materials"] if m["name"] == name)


def test_many_to_many_preserved_and_only_colliding_output_is_rejected(journey, monkeypatch):
    f = journey
    classes = _upload(
        f, "classes.csv", b"id,lang,tag\n01,a,kin\n02,a,body\n03,b,misc\n04,c,kin\n05,,?\n"
    )
    _upload(f, "patterns.csv", b"id,class_ids\nP,01;02\nQ,01\nR,04\nS,03\n")
    host = ResearchTools(f.service, f.config)
    ctx = host.begin(f.owner, f.research["id"])
    listed = host.call(ctx, "research.files", {}).data["value"]
    directory = _view("research.files", listed)["data"]["value"]["files"]
    uploads = {item["filename"]: item["complete_file"] for item in directory}
    files = [uploads[name] for name in ("classes.csv", "patterns.csv")]
    producer = _run(
        f,
        files,
        """import csv,json
from pathlib import Path
def read(name):
    return list(csv.DictReader(open(Path("files")/name)))
classes,patterns=map(read,NAMES)
keys={r["id"] for r in classes}
with open("outputs/links.csv","w",newline="") as fh:
    writer=csv.writer(fh)
    writer.writerow(["pattern","class"])
    for pattern in patterns:
        for ref in pattern["class_ids"].split(";"):
            assert ref in keys
            writer.writerow([pattern["id"],ref])
""".replace("NAMES", repr([m["name"] for m in files])),
    )
    run_root = f.root + "/code-runs/" + producer["id"]
    path = run_root + "/files/links.csv"
    original = f.a.get(path).content
    assert list(csv.reader(io.StringIO(original.decode()))) == [
        ["pattern", "class"],
        ["P", "01"],
        ["P", "02"],
        ["Q", "01"],
        ["R", "04"],
        ["S", "03"],
    ]
    assert f.b.get(path).status_code in {403, 404}
    saved = host.call(
        ctx,
        "code.artifact",
        {
            "run_id": producer["id"],
            "name": "links.csv",
            "row_indices": [4, 2, 0, 1],
        },
    ).data["value"]
    available = _view("code.artifact", saved)["data"]["value"]
    assert available["complete_file"] == _view("code.execute", producer)["table_mounts"][0]
    selected = available["selected_file"]
    again = [
        dict(kind="run_input", run_id=producer["id"], input_name=old["name"], name=alias)
        for old, alias in zip(files, ("groups", "patterns"), strict=True)
    ]
    first, second, *_ = f.assets.connections.objects(source="grambank")
    x, y = first["object_id"], second["object_id"]
    # a and b denote the same verified language. The auxiliary files have no language axis.
    script = """import csv,json
from pathlib import Path
read=lambda name:list(csv.DictReader(open(Path("files")/name)))
rows=read(LINKS)
assert [r["pattern"] for r in rows]==["S","Q","P","P"]
assert len(read("groups"))==5 and len(read("patterns"))==4
inputs=[
    dict(file=LINKS,fields=[dict(field="class")]),
    dict(file="patterns",record_key="id",fields=[dict(field="class_ids")]),
    dict(file="groups",record_key="id",object_key="lang",object_kind="language",
         object_mapping=MAPPING,fields=[dict(field="tag")])]
sources=[dict(file="groups",variable_id="tag",object_keys=["a"]),
         dict(file="patterns",variable_id="class_ids",record_keys=["P","Q"]),
         dict(file=LINKS,variable_id="class",row_indices=[2,3,1])]
d=dict(inputs=inputs,object_source=dict(file="groups",field="tag"),coverage="subset",
    description="Count links for source a only",declared_type="continuous")
def write(name,values):
    Path("outputs/"+name+".measurement.json").write_text(json.dumps(dict(d,name=name,values=values)))
write("links",[dict(object_key=MAPPING["a"],value=len(sources[-1]["row_indices"]),sources=sources)])
write("conflict",[dict(object_key="a",value=1),dict(object_key="b",value=2)])
write("unlinked",[dict(object_key="b",value=1,sources=[
    dict(file="groups",variable_id="tag",record_keys=["05"])])])
write("bad_position",[dict(object_key="a",value=2,sources=[
    dict(file=LINKS,variable_id="class",row_indices=[4])])])
""".replace("LINKS", repr(selected["name"])).replace("MAPPING", repr({"a": x, "b": x, "c": y}))
    consumer = _run(f, [*again, selected], script)
    endpoint = f.root + "/code-runs/" + consumer["id"] + "/measurements"
    called = []
    original_parser = code_measurements.record_table

    def parse(data, fmt, sheet):
        called.append((fmt, sheet))
        return original_parser(data, fmt, sheet)

    monkeypatch.setattr(code_measurements, "record_table", parse)
    by_name = {v["artifact_name"].split(".")[0]: v for v in ok(f.a.get(endpoint))}
    assert by_name["links"]["error"] is None
    assert by_name["unlinked"]["error"] is None
    assert "多个输出值" in by_name["conflict"]["error"]
    assert "row_indices" in by_name["bad_position"]["error"]
    assert f.a.post(endpoint, json={"name": "conflict.measurement.json"}).status_code == 400
    assert not ok(f.a.get(f.root))["products"]
    assert f.b.get(endpoint).status_code in {403, 404}
    material = _material(f, endpoint, "links")
    other = _material(f, endpoint, "unlinked")
    assert len(called) == 3  # 4 previews, one rejected save and two successful saves
    product = ok(f.a.get(f.root + "/transforms/" + material["measurement"]["id"]))
    [item] = product["observations"]
    assert (item["object_key"], item["value"], item["unit_observation_count"]) == (x, 3, 1)
    originals = item["raw_record"]["inputs"]
    uses = {u["file"]: u for u in item["raw_record"]["origins"]}

    def used(name, role="record_indices"):
        use = uses[name]
        return [originals[use["variable_id"]][i]["raw_record"] for i in use[role]]

    assert [r["record_id"] for r in used("groups", "anchor_indices")] == ["01", "02", "03"]
    assert [r["record_id"] for r in used("groups")] == ["01", "02"]
    assert all(r["file_id"] == classes["id"] for r in used("groups"))
    assert [r["record_id"] for r in used("patterns")] == ["P", "Q"]
    links = used(selected["name"])
    assert [r["mount_index"] for r in links] == [2, 3, 1]
    assert [r["ordinal"] for r in links] == [1, 2, 3]
    assert {r["sha256"] for r in links} == {producer["artifacts"][0]["sha256"]}
    assert [r["record"]["class"] for r in links] == ["01", "02", "01"]
    # Calculation-only records cannot expand the object population.
    result = ok(
        f.a.post(f.root + "/exploration/read", json={"variables": [material["id"], other["id"]]})
    )
    assert result["total"] == 2
    assert {row["object_key"] for row in result["observations"]} == {x}
    assert f.a.get(path).content == original
    mounted = code._root(f.service, f.research["id"], consumer["id"]) / "files" / "groups"
    mounted.chmod(0o600)
    mounted.write_bytes(mounted.read_bytes().replace(b"kin", b"new"))
    assert f.a.post(endpoint, json={"name": "links.measurement.json"}).status_code == 409
    assert len(called) == 3
    assert f.a.get(path).content == original
    assert len(ok(f.a.get(f.root))["products"]) == 2


def test_file_aliases_keep_individual_row_choices_and_ambiguous_ids_do_not_block_use(journey):
    f = journey
    doc = _upload(f, "responses.csv", b"id,language,n\nr1,x,4\nr1,x,5\nr3,y,6\n")
    target = f.assets.connections.objects(source="grambank")[0]["object_id"]
    materials = []
    for i, name in enumerate(["first", "another"]):
        files = [dict(kind="upload", name=name, file_id=doc["id"])]
        run = _run(
            f,
            files,
            f"""import csv, json
from pathlib import Path
name = {name!r}
rows = list(csv.DictReader(open(Path("files")/name)))
source = dict(file=name, fields=[dict(field="n")], object_key="language",
              record_key="id", object_kind="language", object_mapping={{"x": {target!r}}})
def write(suffix, coverage="subset", **selector):
    used = dict(file=name, variable_id="n", **selector)
    value = dict(object_key="x",value=int(rows[{i}]["n"]),sources=[used])
    definition = dict(name=name+suffix, description="One specified row", declared_type="continuous",
                      inputs=[source],object_source=dict(file=name,field="n"),
                      values=[value],coverage=coverage)
    Path("outputs/"+name+suffix+".measurement.json").write_text(json.dumps(definition))
write("",row_indices=[{i}])
write("_ambiguous",record_keys=["r1"])
write("_full",coverage="full",row_indices=[0])
""",
        )
        endpoint = f.root + "/code-runs/" + run["id"] + "/measurements"
        by_name = {v["artifact_name"].split(".")[0]: v for v in ok(f.a.get(endpoint))}
        assert "record_keys" in by_name[name + "_ambiguous"]["error"]
        assert "coverage=subset" in by_name[name + "_full"]["error"]
        material = _material(f, endpoint, name)
        materials.append(material["id"])
        product = ok(f.a.get(f.root + "/transforms/" + material["measurement"]["id"]))
        [output] = product["observations"]
        raw = output["raw_record"]
        [use] = raw["origins"]
        assert use["anchor_indices"] == [0, 1]
        assert use["record_indices"] == [i]
        chosen = raw["inputs"][use["variable_id"]][i]["raw_record"]
        assert chosen["file_id"] == doc["id"] and chosen["file"] == name
        assert chosen["ordinal"] == i + 1 and chosen["record_id"] == "r1"
    combined = ok(f.a.post(f.root + "/exploration/read", json={"variables": materials}))
    assert sorted((o["object_key"], o["value"]) for o in combined["observations"]) == [
        (target, 4),
        (target, 5),
    ]
    assert len(f.service.preview_tables._tables) == 1
    version = ok(f.a.get(f.root))["version"]
    assert f.a.request("DELETE", f.root, json=op(expected_version=version)).status_code == 200
    assert not f.service.preview_tables._tables


def test_run_and_individual_reads_offer_compatible_mounts_across_table_formats(journey):
    f = journey
    run = _run(
        f,
        [],
        r"""from pathlib import Path
from openpyxl import Workbook
p = Path("outputs")
(p / "links.tsv").write_text("key\tx\n001\tvalue\n")
(p / "records.json").write_text('[{"key": 1}, {"key": "1"}]')
for stem in ["left", "right"]:
    book = Workbook()
    sheet = book.active
    sheet.append(["key", "meaning"])
    sheet.append([1, stem])
    book.save(p / (stem + ".xlsx"))
""",
    )
    host = ResearchTools(f.service, f.config)
    ctx = host.begin(f.owner, f.research["id"])
    receipt = _view("code.execute", run)
    assert "chart_source" not in receipt
    by_name = {m["artifact_name"]: m for m in receipt["table_mounts"]}
    assert set(by_name) == {"left.xlsx", "right.xlsx", "links.tsv"}
    mounts = []
    for name in (*by_name, "records.json"):
        saved = host.call(ctx, "code.artifact", {"run_id": run["id"], "name": name})
        mount = _view("code.artifact", saved.data["value"])["data"]["value"]["complete_file"]
        if name in by_name:
            assert by_name[name] == mount
        mounts.append(mount)
    assert len({item["name"] for item in mounts}) == 4
    names = {item["artifact_name"]: item["name"] for item in mounts}
    target = f.assets.connections.objects(source="grambank")[0]["object_id"]
    consumer = _run(
        f,
        mounts,
        r"""import json
from pathlib import Path
from openpyxl import load_workbook
paths = {k:Path("files")/v for k,v in NAMES.items()}
assert paths["links.tsv"].read_text().splitlines()[1].split("\t") == ["001","value"]
assert [r["key"] for r in json.loads(paths["records.json"].read_text())] == [1,"1"]
for stem in ["left", "right"]:
    assert load_workbook(paths[stem+".xlsx"]).active["B2"].value == stem
subjects = dict(file=paths["links.tsv"].name, object_key="key", object_kind="language",
                object_mapping={"001": TARGET}, fields=[dict(field="x")])
data = dict(file=paths["records.json"].name, record_key="key", fields=[dict(field="key")])
used = dict(file=data["file"],variable_id="key",record_keys=["1",1])
value = dict(object_key="001",value=len(used["record_keys"]),sources=[used])
declaration = dict(inputs=[subjects, data],object_source=dict(file=subjects["file"], field="x"),
                   name="typed",description="Count of selected records",
                   declared_type="continuous",values=[value])
Path("outputs/typed.measurement.json").write_text(json.dumps(declaration))
""".replace("NAMES", repr(names)).replace("TARGET", repr(target)),
    )
    endpoint = f.root + "/code-runs/" + consumer["id"] + "/measurements"
    material = _material(f, endpoint, "typed")
    product = ok(f.a.get(f.root + "/transforms/" + material["measurement"]["id"]))
    raw = product["observations"][0]["raw_record"]
    use = next(v for v in raw["origins"] if v["file"] == names["records.json"])
    rows = raw["inputs"][use["variable_id"]]
    assert [rows[i]["ordinal"] for i in use["record_indices"]] == [2, 1]
