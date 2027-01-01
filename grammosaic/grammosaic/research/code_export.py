"""Portable coordinates for a selected CSV. Never interpret free text as evidence."""

import csv
import io
import json
import re
from collections import defaultdict, deque

from grammosaic.data.sources.foundation import snapshot_version
from grammosaic.errors import ConflictError, GrammosaicError, InvalidInputError
from grammosaic.research import code, code_basis, common_samples
from grammosaic.research.code_inputs import ResolvedCodeFile
from grammosaic.research.knowledge import assets, sources
from grammosaic.research.knowledge.export import archive
from grammosaic.research.knowledge.models import SourceChoice
from grammosaic.research.knowledge.scope import public_address
from grammosaic.storage.workspace import CodeRecordLinks

FIELDS = (
    "relation",
    "output_row_index",
    "input_name",
    "kind",
    "input_sha256",
    "input_row_index",
    "source",
    "version",
    "table",
    "source_row_index",
    "record_id",
    "ordinal",
    "locator",
    "sample_ref",
    "parent_index",
    "site_index",
    "language_key",
    "society_key",
    "qualification",
    "weight",
    "column_id",
    "object_key",
    "source_position",
    "observation_id",
)


def _cell(value):
    """Keep source names reversible without making a new spreadsheet formula."""
    if not isinstance(value, str):
        return value
    visible = value.lstrip().lstrip("\ufeff").lstrip()
    if value.startswith(("'", "\r", "\n", "\t")) or visible.startswith(
        ("=", "+", "-", "@", "＝", "＋", "－", "＠")
    ):
        return "'" + value
    return value


def _observation(record):
    location = record.get("location") or {}
    origin = location.get("source") or record.get("source") or {}
    return dict(
        source=origin.get("source"),
        version=origin.get("version"),
        table=location.get("table"),
        ordinal=location.get("ordinal"),
        observation_id=record.get("observation_id"),
        object_key=record.get("object_key"),
    )


def _members(ctx, sample, selected=None):
    """Only resolve frozen pages referenced by these members, once per column."""
    ref = sample["sample_ref"]
    parent = sample
    members = sample["members"]
    indices = range(len(members))
    if sample.get("match_filter") and any("parent_index" not in m for m in members):
        parent = common_samples.materialize(*ctx, ref.partition("/")[0])
        indices = [
            i
            for i, row in enumerate(parent["members"])
            if row["qualification"] == sample["match_filter"]
        ]
        if len(indices) != len(members):
            raise ConflictError("固定配对的成员数与冻结样本不一致。")
    selected = range(len(members)) if selected is None else selected
    positions = (pair for i in selected for pair in members[i].get("source_positions", {}).items())
    originals = common_samples.member_source_positions(*ctx, ref, positions)
    for i in selected:
        member = members[i]
        parent_index = member.get("parent_index")
        if parent_index is None:
            parent_index = indices[i]
            if parent is not sample:
                original = parent["members"][parent_index]
                if original["object_keys"] != member["object_keys"]:
                    raise ConflictError("固定配对与冻结样本的成员位置不一致。")
        for column, key in member["object_keys"].items():
            position = member.get("source_positions", {}).get(column)
            identity = member["observation_ids"].get(column)
            source = dict(object_key=key, observation_id=identity)
            if position is not None:
                record = originals.get((column, position))
                if (
                    not record
                    or record["object_key"] != key
                    or record["observation_id"] != identity
                ):
                    raise ConflictError("冻结样本所指的原始观察与成员不一致。")
                source = _observation(record)
            yield dict(
                input_row_index=i,
                parent_index=parent_index,
                sample_ref=ref,
                language_key=member.get("language_key"),
                society_key=member.get("society_key"),
                qualification=member.get("qualification"),
                weight=member.get("weight"),
                column_id=column,
                source_position=position,
                **source,
            )


def _native_rows(ctx, run_id, item, selected=None):
    service, _, study = ctx
    data = code.verified_input_bytes(service, study, run_id, item)
    table = json.loads(data)
    if item.kind == "source_table":
        for i, row in enumerate(table.get("rows", ())):
            address = public_address(table, row)
            yield dict(
                input_row_index=i,
                source=address["source"],
                version=address["version"],
                table=address["table"],
                record_id=address["record"],
                ordinal=address["ordinal"],
            )
    elif "members" in table:
        yield from _members(ctx, table, selected)
    else:
        # A diagnostic selection is indexed by candidate, not by joint-sample member.
        for i, row in enumerate(table["rows"]):
            raw = row["original"]
            for column, material in raw["materials"].items():
                for record in material["records"] or [{}]:
                    yield dict(
                        input_row_index=i,
                        sample_ref=table["sample_ref"],
                        site_index=row.get("site_index"),
                        language_key=row["language_key"],
                        society_key=row["society_key"],
                        qualification=(raw.get("fixed_match") or {}).get("qualification"),
                        column_id=column,
                        **_observation(record),
                    )


def _file_origin(study, file):
    data = file["provenance"]
    if file["kind"] == "upload":
        original = data["upload"]
        return dict(source=original["filename"], version=original["sha256"])
    if file["kind"] == "artifact":
        original = data["artifact"]
        address = dict(execution=sources.fingerprint([study, data["run_id"], original["name"]]))
        if pointer := data.get("selection", {}).get("pointer"):
            address["pointer"] = pointer
        return dict(
            source=original["name"],
            version=original["sha256"],
            locator=json.dumps(address, ensure_ascii=False),
        )
    if file["kind"] == "source_table":
        return dict(
            source=data.get("source"),
            version=snapshot_version(data.get("source_identity") or {}),
            table=data.get("table"),
        )
    if file["kind"] == "common_sample":
        return dict(sample_ref=data["sample_ref"])
    if file["kind"] == "knowledge" and not data.get("borrowed"):
        return dict(source=data.get("input_name", "table.csv"), version=file["sha256"])
    return {}


def _row_links(ctx, run, output, file, uses):
    """Merge all references from one output row to the same mounted input."""
    selected = (file["provenance"].get("selection") or {}).get("row_indices")
    fields = {}
    declared = False
    for use in uses:
        if field := use.get("source_rows_column"):
            fields[field] = None
        else:
            declared = True
            if use.get("row_indices") or selected:
                for i in use.get("row_indices") or range(len(selected)):
                    yield dict(input_row_index=i, source_row_index=selected[i] if selected else i)
    if not fields:
        return
    columns = []
    with ctx[0].database.session() as session:
        for field in fields:
            key = (run["id"], output, file["name"], field)
            if saved := session.get(CodeRecordLinks, key):
                columns.append(saved.positions)
    unresolved = len(columns) != len(fields)
    if unresolved:
        yield dict(relation="unresolved")
    # The index addresses the original artifact, even after a reordered remount.
    by_original = {original: i for i, original in enumerate(selected or ())}
    for i, groups in enumerate(zip(*columns, strict=True)):
        rows = dict.fromkeys(row for group in groups for row in group)
        if not rows and not unresolved and not declared:
            yield dict(relation="empty", output_row_index=i)
        for row in rows:
            yield dict(
                relation="output_row",
                output_row_index=i,
                source_row_index=row,
                input_row_index=by_original[row] if selected else row,
            )


def _run(ctx, identity):
    return code.read_run_fields(
        *ctx,
        identity,
        "id",
        "status",
        "artifacts",
        "science_choices",
        "assessment",
        "resolved_files",
        "source_refs",
        "input_manifest",
    )


def _member_edges(ctx, run, output):
    """Follow declared positions through detail files, even after selected rows are remounted."""
    queue = deque([(run["id"], output, None)])
    runs = {run["id"]: run}
    seen = set()
    samples = {}
    declared = set()
    with ctx[0].database.session() as session:
        while queue:
            identity, table, selected = queue.popleft()
            if identity not in runs:
                runs[identity] = _run(ctx, identity)
            for item, use in code_basis.bound_inputs(runs[identity], table):
                member = item["kind"] == "common_sample"
                if not member and item["kind"] != "artifact":
                    continue
                if not (column := use.get("source_rows_column")):
                    if member:
                        declared.add((identity, item["name"]))
                    continue
                key = identity, table, use["name"], column
                saved = session.get(CodeRecordLinks, key)
                if member:
                    _, links = samples.setdefault((identity, item["name"]), (item, {}))
                    if saved is None:
                        links[None, None] = "unresolved"
                        continue
                elif saved is None:
                    continue
                else:
                    # Only a script's declared sibling or a verified artifact can continue.
                    origin = item.get("provenance") or item
                    parent = (
                        origin["run_id"],
                        (
                            origin["artifact"]["name"]
                            if "artifact" in origin
                            else origin["artifact_name"]
                        ),
                    )
                    if parent == (run["id"], output):
                        continue
                upstream = defaultdict(dict)
                for row in range(len(saved.positions)) if selected is None else selected:
                    for final in (row,) if selected is None else selected[row]:
                        if member and not saved.positions[row]:
                            links[final, None] = "empty"
                        for index in saved.positions[row]:
                            if member:
                                links[final, index] = "output_row"
                            elif (*parent, index, final) not in seen:
                                seen.add((*parent, index, final))
                                upstream[index][final] = None
                if upstream:
                    queue.append((*parent, upstream))
    for key in declared & samples.keys():
        # The mount also informed the output in a way that has no row map.
        samples[key][1].setdefault((None, None), "declared")
    return samples


def _member_rows(ctx, samples):
    for (run_id, name), (file, links) in samples.items():
        item = ResolvedCodeFile.model_validate(file)
        selected = dict.fromkeys(i for _, i in links if i is not None)
        native = defaultdict(list)
        if selected:
            for row in _native_rows(ctx, run_id, item, selected):
                native[row["input_row_index"]].append(row)
        # Different detail rows may contribute different samples to a single
        # contrast. One empty path never cancels a member from another path.
        contributed = {row for row, i in links if i is not None}
        for (output_row, i), relation in links.items():
            if relation == "empty" and (output_row in contributed or (None, None) in links):
                continue
            for row in native[i] if i is not None else [{}]:
                yield dict(
                    input_name=name,
                    kind=item.kind,
                    input_sha256=item.sha256,
                    output_row_index=output_row,
                    relation=relation,
                    **{"sample_ref": item.provenance["sample_ref"], **row},
                )


def _file_rows(ctx, run, output, samples):
    files = {f["name"]: f for f in run["resolved_files"]}
    products = {item["name"]: item for item in run["artifacts"]}
    bindings = defaultdict(list)
    for item, use in code_basis.bound_inputs(run):
        if use["output"] != output:
            continue
        name = use["name"]
        if name not in files:
            # A sibling detail table is not a mounted user file.
            original = products[item["artifact_name"]]
            files[name] = dict(
                name=name,
                kind="artifact",
                sha256=original["sha256"],
                provenance={"artifact": original, "run_id": run["id"]},
            )
        bindings[name].append(use)
    for name, file in files.items():
        if (run["id"], name) in samples:
            continue
        meta = file["provenance"]
        if meta.get("borrowed"):
            continue  # A temporary personal reading grants no permission to export its data.
        base = dict(
            input_name=name,
            kind=file["kind"],
            input_sha256=file["sha256"],
            relation="declared" if name in bindings else "available",
            **_file_origin(ctx[2], file),
        )
        found = False
        if file["kind"] in {"source_table", "common_sample"}:
            if name in bindings or not bindings:
                for row in _native_rows(ctx, run["id"], ResolvedCodeFile.model_validate(file)):
                    found = True
                    yield {**base, **row}
        else:
            for link in _row_links(ctx, run, output, file, bindings.get(name, ())):
                found = True
                yield {**base, **link}
        if not found:
            yield base


def _value_rows(ctx, run):
    names = {i["name"] for i in run.get("input_manifest") or ()}
    for ref in run.get("source_refs") or ():
        name = ref.get("name")
        if not isinstance(name, str) or name not in names:
            continue
        if not isinstance(ref.get("locations"), list):
            continue
        for raw in ref["locations"]:
            try:
                choice = SourceChoice(target=raw)
                if choice.target.kind not in {
                    "input",
                    "upload",
                    "passage",
                    "observation",
                    "measurement",
                    "code",
                }:
                    continue
                addresses = sources.input_addresses(ctx, choice)
            except (ValueError, GrammosaicError):
                yield dict(input_name=name, kind="value", relation="unresolved")
                continue
            for address in addresses:
                if not address:
                    yield dict(input_name=name, kind="value", relation="unresolved")
                else:
                    yield from _available_rows(name, address, choice.target.pointer)


def _public_label(text):
    return isinstance(text, str) and not re.search(
        r"[\x00-\x1f\\]|(?:file|result|unit|reading):|(?:^|\s|\.\.)/[^\s]", text, re.I
    )


def _publication_locator(address):
    """Keep public bibliographic fields only, never a library record or a local file path."""
    def labels(item, *keys):
        return {key: item[key] for key in keys if _public_label(item.get(key))}

    fields = labels(address, "title", "section", "year")
    for key in ("page", "year"):
        if type(address.get(key)) is int:
            fields[key] = address[key]
    for key, pattern in (("file_sha256", r"[a-f0-9]{64}"), ("doi", r"10\.\d{4,9}/[\w.():;-]+")):
        value = address.get(key)
        if isinstance(value, str) and re.fullmatch(pattern, value):
            fields[key] = value
    if isinstance(chapter := address.get("chapter"), dict):
        public = labels(chapter, "id", "title", "authors")
        url = chapter.get("url")
        if isinstance(url, str) and re.fullmatch(r"https://wals\.info/chapter/[\w.-]+", url):
            public["url"] = url
        if public:
            fields["chapter"] = public
    return fields


def _available_rows(name, address, pointer):
    source = address["source"]
    if address["type"] == "publication":
        where = _publication_locator(address)
        if not _public_label(source):
            source = where.get("title", "文献")
    else:
        keys = (
            "member", "execution", "sheet", "field", "pointer",
            "page_start", "page_end", "line_start", "line_end", "passage_id",
        )
        if address["type"] == "document":
            keys = ("document_id", "section_id", "content_sha256", "text_range", "url")
        where = {k: address[k] for k in keys if k in address}
    if pointer:
        where.setdefault("pointer", pointer)
    for row in address.get("rows") or [None]:
        yield dict(
            input_name=name,
            kind=address["type"],
            relation="available",
            source=source,
            version=address["version"],
            table=address.get("table"),
            source_row_index=row,
            record_id=address.get("record"),
            ordinal=address.get("ordinal"),
            locator=json.dumps(where, ensure_ascii=False) if where else None,
        )


def bundle(service, owner, study, run_id, name):
    ctx = service, owner, study
    data, artifact = code.calculation_input(*ctx, run_id, name)
    if not artifact.name.lower().endswith(".csv"):
        raise InvalidInputError("只有已保存的 CSV 表可以连同来源清单导出。")
    run = _run(ctx, run_id)
    samples = _member_edges(ctx, run, name)
    text = io.StringIO(newline="")
    write = csv.writer(text).writerow
    write(FIELDS)
    for rows in (
        _file_rows(ctx, run, name, samples),
        _member_rows(ctx, samples),
        _value_rows(ctx, run),
    ):
        for row in rows:
            write([_cell(row.get(k)) for k in FIELDS])
    files = {"table.csv": data, "sources.csv": text.getvalue().encode("utf-8-sig")}
    manifest = dict(
        schema="grammosaic-table/1",
        artifact=dict(
            name=artifact.name,
            sha256=artifact.sha256,
            bytes=len(data),
            execution=sources.fingerprint([study, run_id, artifact.name]),
        ),
        files={k: dict(sha256=assets.digest(v), bytes=len(v)) for k, v in files.items()},
        samples=[_sample(item) for item in run["resolved_files"] if item["kind"] == "common_sample"]
        + [_sample(item) for (rid, _), (item, _) in samples.items() if rid != run_id],
    )
    files["manifest.json"] = json.dumps(manifest, ensure_ascii=False, indent=2).encode()
    files["README.txt"] = _INSTRUCTIONS.encode()
    return archive(service, files)


def _sample(item):
    info = item["provenance"]
    sample = dict(input_name=item["name"], sha256=item["sha256"])
    for field in ("sample_ref", "weighting", "unit", "match_filter"):
        if field in info:
            sample[field] = info[field]
    if estimate := (info.get("sample_reading") or {}).get("estimate"):
        # A view's current search or highlighted row does not restrict the mounted
        # members. Export the allocation and contrast, never the researcher's search.
        sample["estimate"] = {
            key: estimate[key]
            for key in (
                "outcome_id", "category", "contrast", "retain_parent_weights", "allocation_scope"
            )
            if key in estimate
        }
        result = info.get("estimate") or {}
        for key in ("statistic", "direction"):
            if key in result:
                sample["estimate"][key] = result[key]
    if matching := info.get("matching"):
        sample["matching"] = {
            k: matching[k]
            for k in (
                "language_source",
                "society_collection_id",
                "population_id",
                "matching_id",
                "selection",
                "table_ref",
            )
            if k in matching
        }
    return sample


_INSTRUCTIONS = """Grammosaic 研究表格与来源
table.csv 保留原件字节、表头、编码和自由文本。请按文本导入，勿运行公式或外部链接。
若表内有 E 或 H 开头的对话引用（如 E2#/data/value/items），离线不能凭它定位原件。
请按 sources.csv 中的来源、版本和记录编号核查。只有 output_row 表示明确的逐行对应。
manifest.json 列出原文件名、版本指纹及固定配对。SHA256SUMS 可核对包内文件。
samples 记录各输入的口径。estimate 中的 contrast 指明分组列，差值方向为比较组减参照组。
equal_language 默认在全样本内平分每个语言条目的一份权重。若 estimate.allocation_scope 为 compared，
则只在两组并集内平分，组外行保留且权重为零。equal_language_within_group 在各组内分别平分。
仅精确配对时，retain_parent_weights 为真表示沿用限定前的份额，为假表示在保留的成员间重新分配。
这些设置描述挂载的样本。脚本实际使用的行需按 sources.csv 中的关系核对。
sources.csv 为 UTF-8（带 BOM）。请按文本读取，保留前导零。数据格开头的单引号为
电子表格防护前缀，按原文读取时去掉第一个单引号。原表不作这种处理。
relation 中 output_row 为明确记录的逐行来源，empty 为该行明确没有此输入的成员。
同一结果行在多列指向同一输入记录时合并引用。分子和分母的区别须以原表的列为准。
declared 为计算声明使用的输入，available 仅表示运行时可用，不证明用于某一行。
按对象读取的测量如含多条观察，逐条列出来源位置，缺少可核实的记录时不推算位置。
unresolved 表示无法核定对应关系。空白格不代表数值零，不能用同名键或对话别名补齐。
output_row_index 为表中记录，input_row_index 为脚本输入中的位置，source_row_index 为
选择前的原表记录，均从 0 起且不计表头。locator 记录片段、字段或原始选区。
原文指针的 @起点:终点 按该段读件的字符计，从 0 起，含起点、不含终点。
同一执行文件的 execution 与其导出清单对应，文件内容请另按 SHA-256 核对。
共同样本按成员与材料列列出。parent_index 是未筛选冻结样本的成员位置，
source_position 是该列冻结来源记录中的位置，site_index 是诊断候选的位置，
三者都从 0 起。weight 属于该成员，
同一成员的不同材料行不能重复加权。qualification 是所采用配对的对应层级。
ordinal 是原数据库表从 1 起的记录序号。请同时核对 source、version、table 和
record_id 或 observation_id。原表和文献的使用权限由各自来源规定。
"""
