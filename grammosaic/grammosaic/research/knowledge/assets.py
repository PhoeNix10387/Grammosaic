"""The portable part of an edition is an allowlist, never a directory copy."""

from __future__ import annotations

import hashlib
import json

from sqlalchemy import select

from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.research import code_images
from grammosaic.research.knowledge.models import InputVersion, Recipe
from grammosaic.storage.workspace import (
    PersonalKnowledgeFile,
    PersonalKnowledgeRow,
    StudyKnowledgeFile,
    StudyKnowledgeRow,
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def to_bytes(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def _model(row):
    return PersonalKnowledgeFile if isinstance(row, PersonalKnowledgeRow) else StudyKnowledgeFile


def read_bytes(session, row, name, expected=None):
    """Caller must resolve an owned row, never an unscoped edition ID."""
    item = session.get(_model(row), (row.id, name))
    if not item:
        raise NotFoundError("这版未保留所需的文件。")
    if digest(item.data) != item.sha256 or (expected and expected != item.sha256):
        raise ConflictError("这份文件与保存时的版本不符。")
    return item.data


def store_bytes(session, row, contents):
    if not contents:
        return
    session.flush()
    for name, data in contents.items():
        session.add(_model(row)(edition_id=row.id, name=name, sha256=digest(data), data=data))


def copy_bytes(session, original, row):
    model = _model(original)
    names = session.scalars(select(model.name).where(model.edition_id == original.id)).all()
    store_bytes(session, row, {name: read_bytes(session, original, name) for name in names})


def program(ctx, run, output):
    """Keep the executed program revision, even if the working copy advances."""
    from grammosaic.research.code import read_run_fields
    from grammosaic.research.code_workspace import WorkspaceSnapshot, resolve_snapshot

    info = read_run_fields(
        *ctx,
        run,
        "status",
        "language",
        "environment",
        "code",
        "project",
        "workspace_snapshot",
        "resolved_files",
        "inputs",
        "source_refs",
        "cases",
        "assessment",
        "case_results",
    )
    if info["status"] != "succeeded":
        raise InvalidInputError("请选择已完整运行的脚本，或将待核对的结果单独保存为表。")
    if info["project"]:
        raise InvalidInputError(
            "这次计算需要项目目录和启动命令。请从运行记录下载本次复算包，或单独保留结果表。"
        )
    frozen = info["workspace_snapshot"]
    if frozen:
        snap = WorkspaceSnapshot.model_validate(frozen)
        scripts, _ = resolve_snapshot(*ctx, snap)
        entry = snap.entry
    else:
        entry = "main.py" if info["language"] == "python" else "main.R"
        scripts = {entry: info["code"]}
    files = {"program/" + name: source.encode() for name, source in scripts.items()}
    versions = {name: digest(files["program/" + name]) for name in scripts}
    env = info.get("environment") or {}
    if env.get("invocation_sha256") and env.get("runtime_sha256"):
        from grammosaic.research.code_environment import repeat_basis

        recorded = repeat_basis(*ctx, run)["invocation"]["scripts"]
        if recorded != (versions if frozen else {"<inline>": versions[entry]}):
            raise ConflictError("脚本与产生该编码的实际执行版本不符。")
    sources = info.get("source_refs") or ()
    params_are_borrowed = any(ref.get("borrowed") for ref in sources)
    image_params = any(ref.get("image_dependencies") for ref in sources)
    image_files = {
        f["name"] for f in info["resolved_files"] or () if f["provenance"].get("image_dependencies")
    }
    if image_files or image_params:
        code_images.dependencies(*ctx, [run])
    parameters = {
        k: info[k] for k in ("inputs", "cases")
        if info[k] and not (params_are_borrowed or image_params)
    }
    if parameters:
        files["parameters.json"] = to_bytes(parameters)
    notes = []
    if params_are_borrowed:
        notes.append("原计算使用了临时查阅的笔记，未另存这些参数。复算须重新取得依据。")
    if image_files or image_params:
        notes.append("图文原件及相关输入只获准在原研究内使用。复算时请重新选择并授权原件。")
    if any(f["provenance"].get("borrowed") for f in info["resolved_files"] or ()):
        notes.append("临时借用的分类表未随结果另存。复算须重新取得同一版本。")
    if info["cases"]:
        notes.append("逐个方案运行，复算要保留原方案参数和种子。")
    if info["assessment"]:
        notes.append("此运行使用预测检验设置，复算还需重建相应的研究配置。")
    if any(x.get("status") == "failed" for x in info["case_results"] or ()):
        notes.append("原执行中部分方案失败，仅保存所选结果。")
    recipe = Recipe(
        language=info["language"],
        entry=entry,
        output=output,
        scripts=versions,
        scripts_available=True,
        parameters_required=bool(parameters) or params_are_borrowed or image_params,
        parameters_available=bool(parameters),
        inputs=[
            InputVersion(
                **{k: f[k] for k in ("name", "sha256", "format", "kind")},
                available=not (f["provenance"].get("borrowed") or f["name"] in image_files),
            )
            for f in info["resolved_files"] or ()
        ],
        environment={k: env[k] for k in ("runtime_sha256", "invocation_sha256") if env.get(k)},
        notes=notes,
    )
    return recipe, files


def frozen_input(session, row, spec, service):
    """Local permissions reach a frozen run. Personal versions only reach their own bytes."""
    if not spec["available"]:
        raise NotFoundError("未另外保存这项输入。可在当前研究中核对相同版本的文件。")
    if isinstance(row, StudyKnowledgeRow) and (run := row.payload.get("local_program")):
        from grammosaic.research.code import _root, _safe_file

        path = _safe_file(_root(service, row.research_id, run) / "files", spec["name"])
        data = path.read_bytes()
        if digest(data) != spec["sha256"]:
            raise ConflictError("这次计算的冻结输入已变化，不能用其他文件代替。")
        return data
    return read_bytes(session, row, "input/" + spec["name"], spec["sha256"])


def selected_files(session, original, choice, service):
    """Prepare exactly the requested bytes outside the writer transaction."""
    if choice.include == "locations":
        return None, {}
    table = original.payload.get("table")
    if not table:
        if choice.scripts or choice.parameters or choice.input_files:
            raise InvalidInputError("这份笔记没有对应的可执行内容。")
        return None, {}
    import copy

    permitted = copy.deepcopy(table)
    data = {"table.csv": read_bytes(session, original, "table.csv", table["sha256"])}
    if table.get("linked_inputs"):
        data["links.json"] = read_bytes(session, original, "links.json")
    recipe = permitted.get("recipe")
    if not recipe:
        if choice.scripts or choice.parameters or choice.input_files:
            raise InvalidInputError("这份表没有对应的可执行内容。")
        return permitted, data
    if choice.scripts:
        if not recipe["scripts_available"]:
            raise InvalidInputError("这一版未另存可执行脚本。")
        for name, sha in recipe["scripts"].items():
            data["program/" + name] = read_bytes(session, original, "program/" + name, sha)
    recipe["scripts_available"] = choice.scripts
    if choice.parameters:
        if not recipe["parameters_available"]:
            raise InvalidInputError("这一版没有可导出的内联输入。")
        data["parameters.json"] = read_bytes(session, original, "parameters.json")
    recipe["parameters_available"] = choice.parameters
    selected = set(choice.input_files)
    for f in recipe["inputs"]:
        if f["name"] in selected:
            selected.remove(f["name"])
            data["input/" + f["name"]] = frozen_input(session, original, f, service)
            f["available"] = True
        else:
            f["available"] = False
    if selected:
        raise InvalidInputError("只能保留该脚本实际挂载的指定文件。")
    return permitted, data


def mount_name(identity):
    return "coding_" + identity.replace("-", "")[:12] + ".csv"


def table_file(identity):
    return {"kind": "knowledge", "edition_id": identity, "name": mount_name(identity)}


def replay_plan(service, owner, study, query, *, assistant=False):
    """Only exact matches can replace unavailable inputs, even after a rename."""
    from grammosaic.research.files import list_files, verified_original
    from grammosaic.research.knowledge.access import track
    from grammosaic.research.knowledge.tables import accessible

    ctx = service, owner, study
    uploads = {f["sha256"]: f for f in list_files(*ctx)}
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        row = accessible(session, owner, study, query.id)
        local = isinstance(row, StudyKnowledgeRow)
        info = row.payload.get("table", {})
        recipe = info.get("recipe")
        result = {
            "id": row.id,
            "table_available": bool(info),
            "mode": "study" if local else "personal",
            "missing": [],
            "files": [],
        }
        if info:
            result["complete_file"] = table_file(row.id)
        if not recipe:
            result.update(missing=["execution_record"], ready=False)
        else:
            result.update(
                language=recipe["language"],
                entry=recipe["entry"],
                output=recipe["output"],
                notes=recipe["notes"],
                environment=recipe["environment"],
            )
            if not recipe["scripts_available"]:
                result["missing"].append("scripts")
            elif query.program:
                result["program"] = {
                    key: read_bytes(session, row, "program/" + key, sha).decode()
                    for key, sha in recipe["scripts"].items()
                }
            if recipe["parameters_required"]:
                if not recipe["parameters_available"]:
                    result["missing"].append("parameters")
                elif query.program:
                    result["parameters"] = json.loads(read_bytes(session, row, "parameters.json"))
            for spec in recipe["inputs"]:
                name = spec["name"]
                if spec["available"] and local:
                    result["files"].append(
                        {
                            "name": name,
                            "kind": "knowledge",
                            "edition_id": row.id,
                            "input_name": name,
                        }
                    )
                elif uploaded := uploads.get(spec["sha256"]):
                    original, data = verified_original(*ctx, uploaded["id"])
                    try:
                        code_images.upload_dependencies(*ctx, original, data)
                    except InvalidInputError:
                        result["missing"].append("file/" + name)
                        continue
                    result["files"].append(
                        {"name": name, "kind": "upload", "file_id": uploaded["id"]}
                    )
                elif not spec["available"]:
                    result["missing"].append("file/" + name)
                else:
                    result.setdefault("requires_study_copy", []).append(name)
            result["ready"] = not (
                result["missing"] or result.get("requires_study_copy") or recipe["notes"]
            )
        if assistant and not local:
            track(session, study, [row.id], assistant)
        return result


def mount(service, owner, study, item):
    from grammosaic.research.knowledge.tables import accessible

    with service.database.session() as session:
        service.require_owner(session, owner, study)
        row = accessible(session, owner, study, item.edition_id)
        table = row.payload.get("table")
        if not table:
            raise InvalidInputError("请选择可计算的编码表。")
        provenance = {
            "edition_id": row.id,
            "revision": row.revision,
            "unit": table["unit"],
            "key": table["key"],
        }
        if item.adoption_id:
            from grammosaic.research.knowledge.adoption import use_for_mount

            if not isinstance(row, StudyKnowledgeRow) or item.input_name is not None:
                raise InvalidInputError("只有本研究的编码表可以按问题和用途采用。")
            provenance["knowledge_use"] = use_for_mount(session, study, item.adoption_id, row.id)
        if isinstance(row, PersonalKnowledgeRow):
            if item.input_name is not None:
                raise InvalidInputError("借用只提供分类表。原始输入需要获准另存到本研究。")
            provenance["borrowed"] = True
        if item.input_name is None:
            if run := row.payload.get("local_program"):
                grants = code_images.dependencies(service, owner, study, [run])
                if grants:
                    provenance["image_dependencies"] = grants
            return (
                read_bytes(session, row, "table.csv", table["sha256"]),
                "csv",
                table["rows"],
                provenance,
            )
        spec = next(
            (
                x
                for x in (table.get("recipe") or {}).get("inputs", [])
                if x["name"] == item.input_name
            ),
            None,
        )
        if not spec:
            raise NotFoundError("未登记该项复算输入。")
        data = frozen_input(session, row, spec, service)
        return (
            data,
            spec["format"],
            None,
            {"edition_id": row.id, "input_name": spec["name"], "kind": spec["kind"]},
        )
