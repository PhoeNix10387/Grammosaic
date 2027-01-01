"""Exact workbench locations established by a successful original reading."""

import re

from grammosaic.errors import InvalidInputError
from grammosaic.research.objects import RecordTarget
from grammosaic.research.passages import returned_passages
from grammosaic.research.table_locations import (
    table_target,
    unique_column,
    upload_table,
)


def original_reader(target):
    """The same saved coordinates work after a view change or thread loss."""
    if (
        target["kind"] == "code"
        and target.get("artifact_name")
        and not target.get("version")
        and not target.get("column")
        and not target.get("member_focus")
    ):
        return {
            "tool": "code.artifact",
            "arguments": {
                "run_id": target["id"],
                "name": target["artifact_name"],
                **{
                    k: target[k]
                    for k in ("row_indices", "selection_ids", "pointer")
                    if target.get(k)
                },
            },
        }
    return {"tool": "workspace.read", "arguments": {"part": "evidence", "target": target}}


def _under(pointer, base):
    return pointer == base or pointer.startswith(base + "/")


def _estimate_location(sample, selected, part):
    """A proportion is read on its whole side, a numerator on the event only."""
    from grammosaic.research.evidence_parts import SampleReading

    ref = sample["sample_ref"]
    position = dict(selected["estimate"])
    if loc := re.match(r"^/members/(\d+)(?:/|$)", part):
        index = int(loc[1])
        rows = sample.get("members") or []
        if index >= len(rows) or "parent_index" not in rows[index]:
            return []
        position["parent_index"] = rows[index]["parent_index"]
    elif _under(part, "/estimate") and part not in {"/estimate", "/estimate/selected_rows"}:
        # Search and the position of a single member do not define the estimate.
        position.pop("search", None)
        position.pop("parent_index", None)
        position["part"] = "compared"
        if loc := re.fullmatch(r"/estimate/groups/([01])(?:/(\w+))?", part):
            side = ("reference", "comparison")[int(loc[1])]
            event = (
                loc[2] in {"event_rows", "weighted_numerator"}
                and position.get("category") is not None
            )
            position["part"] = side + ("_event" if event else "")
        elif part in {"/estimate/other_group", "/estimate/shared_languages"}:
            position["part"] = part.rsplit("/", 1)[1]
        elif part.startswith("/estimate/restriction/"):
            step = part.rsplit("/",1)[1]
            if step == "full":
                ref = ref.partition("/")[0]
            if step in {"removed", "reweighted"}:
                position["part"] = step
            else:
                position["retain_parent_weights"] = step == "retained"
    elif part and not (
        _under(part, "/estimate") or _under(part, "/sample_reading") or part == "/members"
    ):
        return []
    reading = SampleReading(**{**selected, "estimate": position})
    return [RecordTarget(kind="common_sample", id=ref, sample_reading=reading)]


def _sample(sample, part, reading=None):
    from grammosaic.research.evidence_parts import SampleReading

    ref = sample.get("sample_ref")
    if not ref:
        return []
    table = sample.get("table") or {}
    if not part and (ordered:=sample.get("table_read")):
        reading = {"axes":ordered["column_ids"],"weighting":ordered["weighting"]}
    focus = {"weighting": sample["weighting"]} if sample.get("weighting") else {}
    selected = sample.get("sample_reading") or reading or {}
    if selected.get("estimate"):
        return _estimate_location(sample, selected, part)
    if selected.get("design"):
        focus["design"] = selected["design"]
    if not part or _under(part, "/sample_reading"):
        focus.update(selected)
        if table.get("axes"):
            focus.setdefault("axes", table["axes"])
    elif _under(part, "/selected_cell"):
        focus.update(selected)
        # Citing the whole cell is independent of the particular rate displayed.
        focus["metric"] = part.removeprefix("/selected_cell").lstrip("/") or None
    elif table.get("axes") and _under(part, "/table"):
        focus["axes"] = table["axes"]
        if loc := re.fullmatch(r"/table/cells/(\d+)(?:/([^/]+))?", part):
            point = table["cells"][int(loc[1])]
            focus.update(cell=[point["row"], point["column"]], metric=loc[2])
    elif loc := re.match(r"^/members/(\d+)(?:/(.*))?$", part):
        # A member is addressed in the full sample, never by a filtered page offset.
        if sample.get("selected_cell"):
            if not sample.get("member_indices"):
                return []
            focus["member_index"] = sample["member_indices"][int(loc[1])]
        else:
            focus["member_index"] = (sample.get("offset") or 0) + int(loc[1])
        focus["metric"] = loc[2]
    elif part in {"/count", "/language_count", "/society_count", "/total_weight"}:
        focus["metric"] = part[1:]
    return [
        RecordTarget(
            kind="common_sample", id=ref, sample_reading=SampleReading(**focus) if focus else None
        )
    ]


class _UnresolvedTablePosition(Exception):
    """The selected content cannot be attached to a unique original row or cell."""


def _table_records(target, table, path):
    location = table_target(target, table, path)
    if location is None and path.startswith("/rows/"):
        raise _UnresolvedTablePosition
    return [location] if location else []


def _upload_records(value, pointer):
    """Bind a cited page, row or cell to original positions, not to a tool call."""
    from grammosaic.research.code_inputs import upload_location

    if loc := re.fullmatch(r"/data/value/files/(\d+)", pointer):
        files = value.get("files") or []
        number = int(loc[1])
        file = files[number] if number < len(files) else None
        if file and file.get("id") and file.get("sha256"):
            return [RecordTarget(**upload_location(file))]
        return []
    item = value.get("file") or {}
    if pointer == "/data/value/file" and item.get("id") and item.get("sha256"):
        return [RecordTarget(**upload_location(item))]
    if value.get("format") not in {"csv", "tsv"} or not item.get("id") or not item.get("sha256"):
        return []
    if pointer not in {"", "/data"} and not _under(pointer, "/data/value"):
        return []
    path = "" if pointer in {"", "/data"} else pointer.removeprefix("/data/value")
    table = upload_table(value)
    if not table and value.get("rows") and path in {"", "/rows"}:
        # A nonempty page whose positions disagree cannot become a broader citation.
        raise _UnresolvedTablePosition
    return _table_records(RecordTarget(**upload_location(item)), table, path)


def _json_record(target, value, path):
    """Keep escaped pointer tokens intact when extending a prior JSON selection."""
    from grammosaic.errors import InvalidInputError, NotFoundError
    from grammosaic.research.code_results import at_pointer

    try:
        at_pointer(value, path)
    except (InvalidInputError, NotFoundError):
        return []
    pointer = (target.pointer or "") + path
    return [target.model_copy(update={"pointer": pointer or None})]


def _traced_record(trace, path):
    """An explicit pointer addresses the displayed content, even outside the initial focus."""
    target = RecordTarget.model_validate(trace["target"])
    if not path or target.kind not in {"code", "upload", "knowledge"}:
        return [target]
    if target.kind == "code" and target.artifact_name and target.pointer:
        if _under(path, "/value"):
            return _json_record(target, trace["original"]["value"], path.removeprefix("/value"))
        return [target.model_copy(update={"pointer": None})]
    if _under(path, "/table") and not _under(path, "/table/columns"):
        table = (trace.get("original") or {}).get("table") or {}
        return _table_records(target, table, path.removeprefix("/table"))
    if target.row_indices or target.column:
        # The statement, header and other metadata describe the edition, not a cell.
        return [target.model_copy(update={"row_indices": None, "column": None})]
    return [target]


def _run_product(value, part):
    """The preview is a view of the named product, including its original record numbers."""
    loc = re.fullmatch(r"/(artifacts|saved_tables)/(\d+)(/.*)?", part)
    if not loc:
        return []
    group, index, path = loc[1], int(loc[2]), loc[3]
    entries = value.get(group) or []
    if index >= len(entries) or not (name := entries[index].get("name")):
        return []
    product = RecordTarget(kind="code", id=value["id"], artifact_name=name)
    if not path:
        return [product]
    if group == "saved_tables":
        return _table_records(product, entries[index], path)
    return []


def _saved(original, pointer, kind="observation"):
    root = original.get("result_ref")
    if root and (not pointer or _under(pointer, "/data")):
        return [RecordTarget(kind=kind, id=root, pointer=pointer or "/data")]
    return []


def _definition(item, path):
    ref = item.get("measurement_ref") or {}
    if ref.get("id") and ref.get("digest"):
        return [
            RecordTarget(
                kind="measurement", id=ref["id"], version=ref["digest"], pointer=path or None
            )
        ]
    return []


def _record_content(pointer):
    if pointer in {"", "/data", "/data/value"}:
        return True
    if not pointer.startswith("/data/value/"):
        return False
    return pointer.split("/", 4)[3] in {
        "content",
        "summary",
        "text",
        "title",
        "evidence_scope",
        "qualification",
        "limitations",
        "key_comparisons",
        "judgment_kind",
        "question_uses",
    }


def selected_judgment(original, pointer):
    """Return the saved claim and, only for a selected application, its exact question."""
    data = original.get("data") or {}
    if original.get("tool") == "workspace.read":
        view = data.get("judgments")
        if view and (
            loc := re.fullmatch(
                r"/data/judgments/answers/(\d+)(?:/statement|/title|/qualification|/evidence_scope|/limitations(?:/\d+)?)?",
                pointer,
            )
        ):
            answer = view["answers"][int(loc[1])]
            return answer["record_id"], answer["question_id"]
        trace = data.get("evidence") or {}
        target = trace.get("target") or {}
        if (
            target.get("kind") == "record"
            and (trace.get("original") or {}).get("record_type") == "finding"
            and (
                pointer in {"", "/data", "/data/evidence"}
                or _under(pointer, "/data/evidence/original")
            )
        ):
            return target["id"], None
    if original.get("tool") in {"research.record.read", "research.record.save"}:
        value = data.get("value") or {}
        if value.get("record_type") == "finding" and value.get("id"):
            if loc := re.fullmatch(r"/data/value/question_uses/(\d+)(?:/.*)?", pointer):
                return value["id"], value["question_uses"][int(loc[1])]["question_id"]
            if _record_content(pointer):
                return value["id"], None
    return None, None


def _comparison_inputs(value, part):
    """A changed unused column is not a changed result. Shared stages need both frames."""
    sides = ("left", "right")
    index = re.match(r"^/stages/(\d+)(?:/|$)", part)
    if index and int(index[1]) < len(value.get("stages", [])):
        stage = value["stages"][int(index[1])]["stage"]
        if stage in sides:
            sides = (stage,)
    elif position := re.match(r"^/(left|right)(?:/|$)", part):
        sides = (position[1],)
    columns = {}
    for side in sides:
        frame = value[side]
        table = frame.get("table") or frame
        fields = columns.setdefault(frame["id"], {})
        fields.update(dict.fromkeys(table.get("key", ())))
        if criteria := frame.get("criteria"):
            fields.update(dict.fromkeys(criteria.get("where", {})))
            fields.update(dict.fromkeys(criteria[k] for k in (
                "outcome", "language", "assignment", "weight"
            ) if criteria.get(k)))
            if group := criteria.get("group"):
                fields[group["column"]] = None
        elif value.get("alignment") == "by_declared_keys_in_order":
            comparisons = value["fields"]
            if field := re.match(r"^/fields/(\d+)(?:/|$)", part):
                comparisons = comparisons[int(field[1]):int(field[1]) + 1]
            if not _under(part, "/membership"):
                fields.update(dict.fromkeys(pair[side]["field"] for pair in comparisons))
    return [
        RecordTarget(kind="knowledge", id=identity, column=column)
        for identity, fields in columns.items() for column in (fields or [None])
    ]


_INCOMPLETE = {"failed", "timed_out", "stopped"}
_DIAGNOSTICS = {"status", "error", "stderr", "exit_code"}


def judgment_objects(original, pointer="", *, for_write=False):
    """Keep one reply destination, and index the run alongside its frozen reading."""
    targets = cited_objects(original, pointer, for_write=for_write)
    if (targets and targets[0].kind == "observation"
            and original.get("tool") in {"code.execute", "code.read"}):
        value = original["data"]["value"]
        if value.get("text_field"):
            if value.get("run_status") in _INCOMPLETE | {"succeeded"}:
                targets.append(RecordTarget(kind="code", id=value["run_id"]))
        elif value.get("status") in _INCOMPLETE:
            targets.append(RecordTarget(kind="code", id=value["id"]))
    return targets


def cited_objects(original, pointer="", *, for_write=False):
    """Leave unmatched content readable, but never save an ambiguous row as a broader claim."""
    try:
        return _locations(original, pointer)
    except _UnresolvedTablePosition:
        if for_write:
            raise InvalidInputError(
                "无法唯一定位所引的原行或单元格。请核对原行号，选择列名非空且唯一的字段。"
            ) from None
        return []


def _locations(original, pointer):
    tool = original.get("tool")
    data = original.get("data") or {}
    value = data.get("value") if isinstance(data, dict) else None
    if original.get("status", "ok") != "ok" or not isinstance(data, dict):
        return []
    if (
        tool == "workspace.read"
        and data.get("evidence")
        and (
            pointer in {"", "/data", "/data/evidence"} or _under(pointer, "/data/evidence/original")
        )
    ):
        path = pointer.removeprefix("/data/evidence/original") if _under(
            pointer, "/data/evidence/original"
        ) else ""
        return _traced_record(data["evidence"], path)
    if tool == "workspace.read" and data.get("judgments"):
        identity, _ = selected_judgment(original, pointer)
        if identity:
            return [RecordTarget(kind="record", id=identity)]
        return _saved(original, pointer)
    if tool == "workspace.read" and data.get("inquiry"):
        inquiry = data["inquiry"]
        if pointer in {"/data/inquiry/interest", "/data/inquiry/interest/text"}:
            event = (inquiry.get("interest") or {}).get("message_event_id")
            if event:
                return [RecordTarget(kind="message", id=str(event))]
        if loc := re.fullmatch(
            r"/data/inquiry/items/(\d+)(?:/content(?:/text|/definition)?)?", pointer
        ):
            item = inquiry["items"][int(loc[1])]
            return [RecordTarget(kind="inquiry", id=item["id"], version=str(item["version"]))]
        return _saved(original, pointer)
    if tool in {"variables.read", "variables.source", "measurement.read"}:
        if loc := re.fullmatch(r"/data/items/(\d+)/definition(/.*)?", pointer):
            found = _definition(data["items"][int(loc[1])], loc[2])
            if found:
                return found
        if isinstance(value, dict) and _under(pointer, "/data/value/definition"):
            found = _definition(value, pointer.removeprefix("/data/value/definition"))
            if found:
                return found
        return _saved(original, pointer, "measurement")
    if tool == "research.files" and isinstance(value, dict):
        locations = _upload_records(value, pointer)
        if value.get("format") in {"csv", "tsv"} and _under(pointer, "/data/value/rows"):
            return locations
        return locations or _saved(original, pointer, "passage")
    if tool == "evidence.find_passages" and returned_passages(original, pointer):
        # A page of excerpts is one reading, never an arbitrary first hit.
        return _saved(original, pointer, "passage")
    if tool == "evidence.page":
        if isinstance(value, dict) and value.get("page_image") and pointer in {
            "", "/data", "/data/value", "/data/value/page_image",
        }:
            return _saved(original, "/data/value", "passage")
        return []
    if (tool or "").startswith(("literature.", "web.")) or tool == "research.files":
        return _saved(original, pointer, "passage")
    if not isinstance(value, dict):
        return []
    whole = pointer in {"", "/data", "/data/value"}
    args = original.get("input") or {}
    if not whole and not _under(pointer, "/data/value"):
        return []
    part = pointer.removeprefix("/data/value") if not whole else ""
    if tool == "chart.save":
        # The save receipt belongs to this chart, not to the whole run or to
        # whichever chart was edited last. The request may name an older chart.
        if part and not any(
            _under(part, field) for field in ("/artifact", "/reference", "/record_target")
        ):
            return []
        target = value.get("record_target") or {}
        if (
            target.get("kind") == "code"
            and target.get("id")
            and target.get("artifact_name")
            and target["artifact_name"] == (value.get("artifact") or {}).get("name")
        ):
            return [RecordTarget.model_validate(target)]
        return []
    if tool in {"knowledge.compare","knowledge.contrast"}:
        if value.get("collection")!="study":
            return []
        if loc:=re.match(r"^/records/(\d+)(?:/(left|right))?(?:/|$)",part):
            rows=value.get("records",[])
            if int(loc[1])>=len(rows):
                return []
            row=rows[int(loc[1])]
            targets = []
            for side in ("left", "right"):
                item = row.get(side) or {}
                if (loc[2] and side != loc[2]) or not item.get("target"):
                    continue
                target = RecordTarget.model_validate(item["target"])
                if cell := re.search(r"/values/([^/]+)$", part):
                    column = cell[1].replace("~1", "/").replace("~0", "~")
                    if column not in item.get("values", {}):
                        continue
                    target = target.model_copy(update={"column": column})
                elif key := re.search(r"/(group|language_id|value|assignment_key|weight)$", part):
                    criteria = value[side].get("criteria", {})
                    column = (
                        (criteria.get("group") or {}).get("column") if key[1] == "group"
                        else criteria.get({"value": "outcome", "language_id": "language",
                                           "assignment_key": "assignment"}.get(key[1], key[1]))
                    )
                    if column:
                        target = target.model_copy(update={"column": column})
                targets.append(target)
            return targets
        refs=_saved(original,pointer or "/data/value")
        return [*refs, *_comparison_inputs(value, part)]
    if tool in {"knowledge.read","knowledge.rows"}:
        if value.get("collection")!="study" or not value.get("id"):
            return []
        if tool=="knowledge.read":
            return [RecordTarget(kind="knowledge",id=value["id"])]
        page=value.get("records",[])
        column=None
        if loc := re.fullmatch(r"/records/(0|[1-9][0-9]*)(?:/values(?:/([^/]*))?)?", part):
            index=int(loc[1])
            if index>=len(page):
                raise _UnresolvedTablePosition
            page=[page[index]]
            if loc[2] is not None:
                if re.search(r"~(?![01])", loc[2]):
                    raise _UnresolvedTablePosition
                column = loc[2].replace("~1", "/").replace("~0", "~")
                values = page[0]["values"]
                columns = value.get("columns", list(values))
                if column not in values or not unique_column(columns, column):
                    raise _UnresolvedTablePosition
        elif part not in {"","/records"}:
            return []
        indices=list(dict.fromkeys(record["index"] for record in page))
        return (
            [RecordTarget(kind="knowledge", id=value["id"], row_indices=indices, column=column)]
            if indices
            else []
        )
    if tool in {"code.read", "code.execute"}:
        if tool == "code.read" and value.get("text_field"):
            # A stream can grow between reads. The saved text is the exact
            # excerpt the assistant saw, including for byte-cursor reads.
            if (
                value.get("run_id")
                and args.get("run_id") in {None, value["run_id"]}
                and isinstance(value.get("text"), str)
                and value["text"]
                and (whole or part == "/text")
            ):
                return _saved(original, "/data/value/text")
            return []
        run = value.get("id")
        if not run or args.get("run_id") not in {None, run}:
            return []
        if value.get("status") in _INCOMPLETE:
            # Partial stdout or files cannot stand for a completed result.
            field = part.removeprefix("/")
            if field in _DIAGNOSTICS and value.get(field) not in (None, ""):
                return _saved(original, pointer)
            return []
        if value.get("status") not in {None, "succeeded"}:
            return []
        if value.get("input_file") and (whole or part.startswith("/preview")):
            if (value.get("original") or {}).get("kind") == "upload":
                return [RecordTarget.model_validate(value["original"])]
            return [RecordTarget(kind="input", id=run, artifact_name=value["input_file"])]
        if part.startswith(("/saved_tables/", "/artifacts/")):
            locations = _run_product(value, part)
            if re.match(r"^/saved_tables/[^/]+/(rows|row_indices)(?:/|$)", part):
                return locations
            return locations or _saved(original, pointer)
        if part.removeprefix("/").partition("/")[0] in {"id", "research_id", "status", "run_id"}:
            return []
        return [RecordTarget(kind="code", id=run, pointer=part if part == "/stdout" else None)]
    snapshot = tool == "workspace.reference"
    if snapshot:
        kind = value.get("kind")
        address = value.get("request") or {}
        if kind == "upload" and whole and address.get("file_id") and address.get("sha256"):
            return [RecordTarget(
                kind="upload", id=address["file_id"], version=address["sha256"],
                row_indices=address.get("row_indices"), column=address.get("column"),
            )]
        if kind == "common_sample" and (whole or _under(part, "/value")):
            sample = value.get("value") or {}
            position = part.removeprefix("/value")
            if address.get("source_record") and (
                not position or _under(position, "/observation_evidence")
            ):
                return [RecordTarget.sample_source(address["sample_ref"], address["source_record"])]
            if _under(position, "/diagnosis") and sample.get("diagnosis"):
                return [RecordTarget(
                    kind="common_sample", id=sample["sample_ref"],
                    sample_reading={"audit": sample["diagnosis"]["audit"]},
                )]
            return _sample(sample, position, address.get("sample_reading"))
        if kind == "material" and part == "/measurement_reading/measurement":
            ref = (value.get("measurement_reading") or {}).get("measurement")
            if ref and ref.get("digest"):
                return [RecordTarget(kind="measurement", id=ref["id"], version=ref["digest"])]
        if kind in {"variable", "material", "literature"}:
            return _saved(
                original,
                pointer,
                "passage"
                if kind == "literature"
                else "measurement",
            )
        if kind != "code":
            return []
        run, file = address.get("run_id"), address.get("artifact_name")
    elif tool == "code.artifact":
        run, file = value.get("run_id"), value.get("name")
        if not args.get("source_pointer") and (
            args.get("run_id", run) != run or args.get("name", file) != file
        ):
            return []
    elif tool == "exploration.read" and _under(part, "/descriptive"):
        sample = value.get("descriptive") or {}
        from grammosaic.research.sample_table import descriptive_table
        if (read:=descriptive_table(sample)) and (
            part in {"/descriptive", "/descriptive/pair", "/descriptive/pair/cells"}
            or re.fullmatch(r"/descriptive/pair/cells/(\d+)(?:/([^/]+))?", part)
        ):
            pair = sample["pair"]
            if part.startswith("/descriptive/pair/cells/"):
                i = int(part.split("/")[4])
                if i >= len(pair["cells"]):
                    return []
                # Zeroes for unobserved labels are valid descriptive margins,
                # but may be absent from a table of joint members.
                if not pair["cells"][i]["weight"]:
                    return _saved(original,pointer)
            return _sample({
                "sample_ref":read["sample_ref"],"weighting":read["weighting"],
                "table":{"axes":read["column_ids"],"cells":pair["cells"]},
            }, part.replace("/descriptive/pair","/table").replace("/descriptive",""))
        if part in {"/descriptive", "/descriptive/count", "/descriptive/sample_ref"}:
            return _sample(sample, part.removeprefix("/descriptive"))
        return _saved(original, pointer)
    elif tool == "exploration.diagnose":
        # A diagnostic position contains the candidate scope, including missing
        # endpoints. A page of records or works has its own saved coordinates.
        if (
            value.get("sample_ref")
            and isinstance(value.get("audit"), dict)
            and (not part or part.split("/")[1] in {
                "audit", "base", "selected", "connections", "patterns", "reasons",
                "missing_by_column", "missing_overlaps", "conditions", "group_count",
                "base_group_count", "group_sources", "within_group", "outcome",
                "shared_measurements",
            })
            and (part or value.get("view", "overview") == "overview")
        ):
            return _sample(value, "", {"audit":value["audit"]})
        return _saved(original, pointer)
    elif tool in {"exploration.lists", "exploration.lists.save"}:
        # A membership page, a change set and an edition summary can all
        # name the same list. Keep the exact reading (including empty pages).
        return _saved(original, "/data/value" if whole else pointer)
    elif tool == "exploration.sample":
        # A page about an original object can include excluded records. It cannot
        # be reconstructed from the joint members or their count. Keep empty
        # searches and pages distinct from the enclosing sample as well.
        if whole:
            for field in ("observation_evidence", "relationships", "formation_rows"):
                if value.get(field) is not None:
                    return _saved(original, "/data/value/" + field)
            if args.get("view") == "formation" and value.get("formation") is not None:
                return _saved(original, "/data/value/formation")
            if value.get("levels") is not None:
                # Unavailable codes and their reasons are siblings of levels.
                return _saved(original, "/data/value")
        if part.removeprefix("/").partition("/")[0] in {
            "formation", "formation_rows", "levels", "unavailable_codes", "unavailable_roles",
            "columns", "observation_evidence", "relationships",
        }:
            return _saved(original, pointer)
        return _sample(value, part) or _saved(original, pointer)
    elif tool == "data.connections" and _under(part, "/summary/matched_sample"):
        sample = value["summary"]["matched_sample"]
        return _sample(sample, part.removeprefix("/summary/matched_sample")) or _saved(
            original, pointer
        )
    elif tool in {"research.record.read", "research.record.save"}:
        if value.get("id") and (match := re.match(r"^/key_comparisons/(\d+)(?:/|$)", part)):
            return [RecordTarget(
                kind="record", id=value["id"], pointer="/key_comparisons/" + match[1]
            )]
        if _under(part, "/quantity_readings"):
            from grammosaic.research.quantity_readings import cited_quantities

            # A numeric fragment retains its own manifest position even when the
            # judgment cites several runs or reports the same value twice.
            return [
                RecordTarget.model_validate(q.context["target"])
                for q in cited_quantities("", original, pointer)
            ]
        if _record_content(pointer):
            targets = [RecordTarget.model_validate(t) for t in value.get("evidence_objects", [])]
            if value.get("id"):
                targets.insert(0, RecordTarget(kind="record", id=value["id"]))
            return targets
        return []
    elif tool == "research.history":
        if loc := re.fullmatch(r"/items/(\d+)(?:/text)?", part):
            event = value["items"][int(loc[1])]
            if event.get("kind") in {"message", "result"} and event.get("event_id"):
                return [RecordTarget(kind="message", id=str(event["event_id"]))]
        return _saved(original, pointer)
    elif tool in {"exploration.pairing", "exploration.pairing_compare"}:
        # Pairing pages can describe excluded objects and changes to assignments.
        # The original sample by itself would lose that distinction.
        return _saved(original, pointer)
    elif tool in {"exploration.read", "data.read", "data.connections", "workspace.read"}:
        if (
            tool == "workspace.read"
            and value.get("evidence", {}).get("target")
            and (not part or _under(part, "/evidence/original"))
        ):
            return _traced_record(value["evidence"], part.removeprefix("/evidence/original"))
        return _saved(original, pointer)
    else:
        return []
    if not run or not file:
        return []
    target = dict(kind="code", id=run, artifact_name=file)
    if value.get("comparison") and _under(part, "/comparison"):
        # One aligned change concerns two items, potentially at different
        # original positions. A field of a specific side can name just one.
        change = re.match(r"^/comparison/shared/(\d+)(?:/|$)", part)
        if not change:
            return _saved(original, pointer)
        rows = value["comparison"]["shared"]
        index = int(change[1])
        if index >= len(rows):
            return []
        names = ("before_target", "after_target")
        if match := re.fullmatch(
            r"/comparison/shared/\d+/(?:values_changed|definitions_changed)/[^/]+/(before|after)(?:/.*)?",
            part,
        ):
            names = (match[1] + "_target",)
        return [RecordTarget.model_validate(rows[index][key]) for key in names]
    if value.get("results") and (whole or _under(part, "/results")):
        items = value["results"].get("items") or []
        loc = re.match(r"^/results/items/(\d+)(?:/|$)", part)
        if loc:
            items = items[int(loc[1]) : int(loc[1]) + 1]
        # The page may be a reordered subset. Its local index is not a file index.
        if loc or (not part or part in {"/results", "/results/items"}):
            addressed = [
                RecordTarget.model_validate(row["record_target"])
                for row in items
                if row.get("record_target") and (loc or "values" in row)
            ]
            if addressed:
                return addressed
        return [RecordTarget(**target)]
    if "part" in value and "pointer" in value and (whole or _under(part, "/part")):
        base = RecordTarget(**target, pointer=value["pointer"] or None)
        return _json_record(base, value["part"], part.removeprefix("/part"))
    if "fields" in value and file.lower().endswith(".json") and _under(part, "/fields"):
        return _json_record(RecordTarget(**target), value["fields"], part.removeprefix("/fields"))
    marks = (value.get("visual_selection") or {}).get("items") or []
    rows = (value.get("selection") or {}).get("row_indices") or []
    if marks and (whole or _under(part, "/visual_selection")):
        loc = re.match(r"^/visual_selection/items/(\d+)(?:/|$)", part)
        selected = marks[int(loc[1]) : int(loc[1]) + 1] if loc else marks
        source_at = re.match(r"^/visual_selection/items/\d+/sources/(\d+)(?:/|$)", part)
        if source_at and selected:
            sources = selected[0].get("sources", [])
            n = int(source_at[1])
            if n >= len(sources):
                return []
            origin = sources[n]["reference"]
            indices = origin.get("row_indices") or []
            if indices:
                if upload := origin.get("upload"):
                    source = RecordTarget(
                        kind="upload", id=upload["file_id"],
                        version=upload["sha256"], row_indices=indices,
                    )
                else:
                    source = RecordTarget(
                        kind="code", id=origin["run_id"],
                        artifact_name=origin["artifact_name"], row_indices=indices,
                    )
                path = part[source_at.end(1):]
                if _under(path, "/selection"):
                    return _table_records(
                        source, sources[n].get("selection") or {}, path.removeprefix("/selection")
                    )
                return [source]
        if not selected:
            return []
        # A focus is relative to the exact set of marks in the captured request.
        # A pointer into a single source above refers to that source's own records.
        ids = [m["id"] for m in selected]
        focus = None
        if snapshot and set(ids) == set(address.get("selection_ids") or ()):
            focus = address.get("member_focus")
        return [RecordTarget(**target, selection_ids=ids, member_focus=focus)]
    if (rows and whole) or _under(part, "/selection"):
        return _table_records(
            RecordTarget(**target), value.get("selection") or {}, part.removeprefix("/selection")
        )
    if whole or _under(part, "/content") or _under(part, "/fields"):
        return [RecordTarget(**target)]
    return []
