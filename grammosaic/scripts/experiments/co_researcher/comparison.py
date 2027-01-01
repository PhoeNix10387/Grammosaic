"""核对两次接续的起点。只比较实际送入 CLI 的读件，不猜测服务端缓存。"""

import argparse
import hashlib
import json
from pathlib import Path

from scripts.experiments.co_researcher.endpoint import DATABASE, HOMES, digest, verified_manifest
from scripts.ops.workspace_maintenance import read_database


def signature(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _first_turn(rows, thread):
    # 只核对首个接续步骤。后续步骤可以因模型的选择而不同。
    if not rows or rows[0].get("accepted") != "thread/resume" or rows[0]["thread"] != thread:
        raise ValueError("没有接回指定线程")
    if len(rows) < 3 or "sent" not in rows[1] or rows[2].get("accepted") != "turn/start":
        raise ValueError("首个步骤缺发送记录或接收确认")
    sent = rows[1]["sent"]
    if sent["threadId"] != thread or rows[2]["thread"] != thread or not rows[2]["turn"]:
        raise ValueError("新步骤没有使用原线程")
    return sent, rows[2]["turn"]


def _history(checkpoint, runtime, identity, first_text, original_root):
    folder = HOMES / identity["study"] / "sessions"
    (log,) = (checkpoint / "files" / folder).rglob("*.jsonl")
    resumed = runtime / log.relative_to(checkpoint / "files")
    # 忽略宿主说明中本次隔离目录的随机名称。保留工具、环境权限和其他文字。
    host = []
    with resumed.open("rb") as stream:
        with log.open("rb") as original:
            while chunk := original.read(1024 * 1024):
                if stream.read(len(chunk)) != chunk:
                    raise ValueError("接续前的 CLI 历史发生变化")
        for line in stream:
            item = json.loads(line)
            if item["type"] != "response_item":
                continue
            msg = item["payload"]
            if msg.get("role") not in ("developer", "user"):
                raise ValueError("首问前存在未经归属的模型活动")
            content = msg["content"]
            if msg["role"] == "user" and len(content) == 1 and content[0].get("text") == first_text:
                return host
            for part in content:
                if "text" in part:
                    part["text"] = part["text"].replace(str(original_root) + "/", "<runtime>/")
            host.append([msg["role"], content])
    raise ValueError("找不到与工作台输入匹配的首问")


def _prompt(text, task_id):
    # 只折叠这次新生成的消息归属，不归一化原件、旧任务或用户原话中的标识。
    header, marker, body = text.partition("Grammosaic request:\n")
    if not marker:
        return text
    request = json.loads(body)
    for item in request["input"]:
        if item.get("role") != "developer" or not isinstance(item.get("content"), dict):
            continue
        for change in item["content"].get("research_state_changes", []):
            if (
                change.get("path") == ["current_request", "original_message", "task_id"]
                and change.get("value") == task_id
            ):
                change["value"] = "<current task>"
    return [header, request]


def opening(checkpoint, evidence):
    """核对一次文本追问。只读归档，不要求原工作目录仍在。"""
    start = verified_manifest(checkpoint)
    identity = start["identity"]
    endpoint_hash = digest(checkpoint / "manifest.json")
    if (evidence / "endpoint.sha256").read_text().split()[0] != endpoint_hash:
        raise ValueError("实际重开的研究终点不同")
    end = verified_manifest(evidence / "endpoint")
    runtime = evidence / "endpoint/files"
    task_id = end["identity"]["parent"]
    if end["identity"]["thread"] != identity["thread"] or task_id == identity["parent"]:
        raise ValueError("没有独立接续原线程")
    for name, fingerprint in start["files"].items():
        if name.startswith(("code-runs/", "uploads/")) and end["files"].get(name) != fingerprint:
            raise ValueError("原始材料或计算文件发生变化")
    installation = json.loads((evidence / "installation.json").read_bytes())
    if installation["tool_contract"] != digest(evidence / "tools.json"):
        raise ValueError("安装记录和工具定义不一致")
    rows = [json.loads(line) for line in (evidence / "cli.jsonl").read_text().splitlines()]
    sent, turn = _first_turn(rows, identity["thread"])
    if len(sent["input"]) != 1 or sent["input"][0].get("type") != "text":
        raise ValueError("图像或多段输入需独立核查")
    prompt = sent["input"][0]["text"]
    # 记录绝对路径仅用于识别宿主说明中当次目录名，不在旧目录读取任何内容。
    original_root = Path((evidence / "workdir").read_text().strip()) / "runtime"
    if not original_root.is_absolute():
        raise ValueError("未记录原试验目录")
    host = _history(checkpoint, runtime, identity, prompt, original_root)
    with read_database(runtime / DATABASE) as db:
        (raw,) = db.execute(
            "SELECT payload FROM workspace_tasks WHERE id=? AND research_id=?",
            (task_id, identity["study"]),
        ).fetchone()
        match = db.execute(
            """
            SELECT json_extract(e.payload,'$.data.metrics')
            FROM workspace_task_events e JOIN workspace_tasks t
              ON t.id=e.task_id AND t.generation=e.generation
            WHERE e.task_id=? AND json_extract(e.payload,'$.kind')='model_completed'
            ORDER BY e.id LIMIT 1
        """,
            (task_id,),
        ).fetchone()
    metrics = json.loads(match[0]) if match and match[0] else {}
    if (
        metrics.get("codex_turn_id") != turn
        or metrics.get("codex_thread_id") != identity["thread"]
        or metrics.get("codex_resumed") is not True
    ):
        raise ValueError("工作台回执不能确认这次接续")
    task = json.loads(raw)
    study = task["input"]
    if task["parent_id"] != identity["parent"] or study["id"] != identity["study"]:
        raise ValueError("工作台追问未沿用冻结研究及原任务")
    if study["requirements"] != identity["requirements"]:
        raise ValueError("有效纠正与冻结终点不同")
    # 权限、持续要求、分析、引用与读到的版本都纳入比较。保留实际不同的配置。
    sent["input"][0]["text"] = _prompt(prompt, task_id)
    request = task["request"]
    request.pop("operation_id", None)
    return {
        "task": task_id,
        "turn": turn,
        "start": {
            "endpoint": endpoint_hash,
            "installation": digest(evidence / "installation.json"),
            "configuration": json.loads((evidence / "configuration.json").read_bytes()),
            "model": [rows[0]["model"], rows[0]["effort"]],
            "resources": task["resources"],
            "study": signature(study),
            "question": signature(request),
            "scope": signature([study["web_search_enabled"], study["delegations"]]),
            "corrections": signature(study["requirements"]),
            "history": signature(task["session_context"]),
            "host_messages": signature(host),
            "submission": signature(sent),
        },
    }


def differences(left, right):
    if left["task"] == right["task"] or left["turn"] == right["turn"]:
        raise ValueError("重复回执不能作为独立接续")
    a, b = left["start"], right["start"]
    if not a or not b or a.keys() != b.keys() or not all((*a.values(), *b.values())):
        raise ValueError("起点记录不全")
    return sorted(k for k in a if a[k] != b[k])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("trials", type=Path, nargs=2)
    args = parser.parse_args()
    trials = [opening(args.checkpoint.resolve(), trial.resolve()) for trial in args.trials]
    delta = differences(*trials)
    print(json.dumps({"trials": trials, "differences": delta}, indent=2))
    if delta:
        raise SystemExit("两次接续的条件不同，请单列")


if __name__ == "__main__":
    main()
