"""Export saved evidence for human review, without opening any live resource."""

from __future__ import annotations

import html
import json
import re
from copy import deepcopy
from pathlib import Path
from typing import Any

from grammosaic.assistant.tasks.interpretation_memory import (
    BINDING_FIELDS,
    binding_view,
    frozen_binding,
)

RESOURCE_KEYS = ("literature", "variables", "public_export")


def _walk(value: Any, path: str = ""):
    if isinstance(value, dict):
        yield path, value
        for key, child in value.items():
            escaped = key.replace("~", "~0").replace("/", "~1")
            yield from _walk(child, path + "/" + escaped)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk(child, path + "/" + str(index))


def _resolve(artifacts: dict, reference: str):
    if not isinstance(reference, str) or not reference or reference.count("#") > 1:
        raise ValueError("Invalid saved reference")
    root, separator, pointer = reference.partition("#")
    value = artifacts[root]
    if value.get("status") != "ok" or value.get("result_ref") != root:
        raise ValueError("Result status or reference identity is not valid")
    if separator and pointer and not pointer.startswith("/"):
        raise ValueError("Invalid JSON pointer")
    for token in pointer[1:].split("/") if pointer else []:
        if re.search(r"~(?![01])", token):
            raise ValueError("Invalid JSON pointer escape")
        token = token.replace("~1", "/").replace("~0", "~")
        if isinstance(value, list):
            if not token.isdigit() or str(int(token)) != token:
                raise ValueError("Invalid array index")
            value = value[int(token)]
        elif isinstance(value, dict):
            value = value[token]
        else:
            raise ValueError("Pointer does not address a saved value")
    return value


def build_review(payload: dict) -> tuple[dict, dict]:
    """Pure extraction. Saved records and human assessment remain separate."""
    if not isinstance(payload, dict) or not isinstance(payload.get("task"), dict):
        raise ValueError("Input requires a task object")
    if not isinstance(payload.get("artifacts"), dict) or not all(
        isinstance(key, str) and isinstance(value, dict)
        for key, value in payload["artifacts"].items()
    ):
        raise ValueError("Input requires artifacts mapping references to ToolResult objects")
    if "events" in payload and not isinstance(payload["events"], list):
        raise ValueError("events must be a list")
    saved = deepcopy(payload)
    task, artifacts = saved["task"], saved["artifacts"]
    gaps, versions, queries, candidates, judgments, passages, refs = [], [], [], [], [], [], []
    expected = task.get("resources") or {}
    if not isinstance(expected, dict):
        raise ValueError("task.resources must be an object")
    for key in RESOURCE_KEYS:
        if not isinstance(expected.get(key), str) or not expected[key]:
            gaps.append(f"Task resource version missing: {key}")
    for ref, artifact in artifacts.items():
        actual = artifact.get("resource_versions") or {}
        if not isinstance(actual, dict):
            raise ValueError("artifact.resource_versions must be an object")
        versions.append({"artifact_ref": ref, "recorded": actual})
        if artifact.get("result_ref") != ref:
            gaps.append(f"Artifact reference identity missing or mismatched: {ref}")
        if task.get("research_id") and artifact.get("research_id") != task["research_id"]:
            gaps.append(f"Artifact research identity missing or mismatched: {ref}")
        for key in RESOURCE_KEYS:
            if not isinstance(actual.get(key), str) or not actual[key]:
                gaps.append(f"Artifact resource version missing: {ref}: {key}")
            elif expected.get(key) and actual[key] != expected[key]:
                gaps.append(f"Resource version mismatch: {ref}: {key}")
        if artifact.get("tool") == "literature.quote":
            data = artifact.get("data") or {}
            value = data.get("value", data)
            text = value.get("text") if isinstance(value, dict) else None
            present = (
                isinstance(text, str) and bool(text.strip()) and artifact.get("status") == "ok"
            )
            passages.append(
                {
                    "artifact_ref": ref,
                    "path": "/data/value" if "value" in data else "/data",
                    "body_status": "saved_body" if present else "unread",
                    "source_support": "not_assessed",
                    "relationship": "saved_quotation",
                    "saved": value,
                }
            )
            if not present:
                gaps.append(f"Saved quotation body missing or unsuccessful (unread): {ref}")
        if artifact.get("tool") == "literature.read":
            data = artifact.get("data") or {}
            value = data.get("value", data)
            content = value.get("content") if isinstance(value, dict) else None
            if not isinstance(content, dict):
                gaps.append(f"Saved literature body missing (unread): {ref}")
                passages.append(
                    {"artifact_ref": ref, "path": "/data", "body_status": "unread", "saved": data}
                )
            else:
                content_path = "/data/value/content" if "value" in data else "/data/content"
                for path, block in _walk(content, content_path):
                    # Containers are not passages. Preserve each block's original metadata.
                    parts = path.split("/")
                    block_position = (
                        parts[-1] in {"hit", "reading_span"}
                        or len(parts) > 1
                        and parts[-2] in {"chunks", "adjacent_blocks", "related_units"}
                    )
                    if "hit" in block or not (
                        block_position
                        or path == content_path
                        or any(
                            key in block
                            for key in (
                                "source_text",
                                "text",
                                "identity",
                                "unit_id",
                                "source_unit_id",
                                "chunk_id",
                                "omitted_text_fields",
                            )
                        )
                    ):
                        continue
                    body = next(
                        (
                            block[k]
                            for k in ("source_text", "text")
                            if isinstance(block.get(k), str) and block[k].strip()
                        ),
                        None,
                    )
                    present = body is not None and artifact.get("status") == "ok"
                    passages.append(
                        {
                            "artifact_ref": ref,
                            "path": path,
                            "body_status": "saved_body" if present else "unread",
                            "source_support": "not_assessed",
                            "source": value.get("source"),
                            "relationship": content.get("relationship"),
                            "saved": block,
                        }
                    )
                    if not present:
                        gaps.append(
                            f"Saved literature body missing or unsuccessful (unread): {ref}#{path}"
                        )
                for key, ids in content.items():
                    if key.startswith("deferred_") and isinstance(ids, list):
                        for identity in ids:
                            passages.append(
                                {
                                    "artifact_ref": ref,
                                    "path": content_path + "/" + key,
                                    "body_status": "unread",
                                    "source_support": "not_assessed",
                                    "saved": {"identity": identity, "deferred": True},
                                }
                            )
                            gaps.append(
                                f"Deferred literature identity remains unread: {ref}: {identity}"
                            )
    if not task.get("question"):
        gaps.append("Task question missing")
    source_paths = []
    interpretation_contexts = {}
    for path, node in _walk(saved):
        if node.get("tool") in {"literature.read", "literature.quote"}:
            source_paths.append(path + "/")
        for key in ("queries", "query", "matched_queries"):
            if key in node:
                queries.append({"path": path + "/" + key, "saved": node[key]})
        for section in ("candidates", "adjacent_candidates"):
            if not isinstance(node.get(section), list):
                continue
            for index, candidate in enumerate(node.get(section, [])):
                if not isinstance(candidate, dict):
                    continue
                location = path + "/" + section + "/" + str(index)
                has_definition = isinstance(candidate.get("definition"), str) and bool(
                    candidate["definition"].strip()
                )
                candidates.append(
                    {
                        "path": location,
                        "definition_status": "saved_definition" if has_definition else "unread",
                        "saved": candidate,
                    }
                )
                if not has_definition:
                    gaps.append(f"Candidate definition missing (unread): {location}")
                if not candidate.get("evidence_refs"):
                    gaps.append(f"Candidate evidence references missing: {location}")
        judgment_fields = {
            key: node[key]
            for key in (
                "mapping",
                "interpretation",
                "limitations",
                "qualification",
                "qualifications",
                "gaps",
                "explanation",
                "unresolved",
            )
            if key in node
        }
        claim = len(path.split("/")) > 1 and path.split("/")[-2] == "claims"
        if (judgment_fields or claim) and not any(
            path.startswith(prefix) for prefix in source_paths
        ):
            judgment_fields.update(
                {
                    key: node[key]
                    for key in (
                        "text",
                        "basis",
                        "reason",
                        "rationale",
                        "evidence_refs",
                        "analysis_fact_refs",
                        "fact_refs",
                        "result_ref",
                        "plan_ref",
                        "contrast_names",
                        "citation_status",
                        "citation_issues",
                    )
                    if key in node
                }
            )
            subject = {
                key: node[key] for key in ("id", "name", "measurement", "concept") if key in node
            }
            if isinstance(node.get("branch"), dict) and "concept" in node["branch"]:
                subject["concept"] = node["branch"]["concept"]
            judgment = {
                "path": path,
                "attribution": "saved_record_not_human_acceptance",
                "subject": subject,
                "saved": judgment_fields,
            }
            # Context retains the original parent binding, without copying sibling claims.
            parent_path = path.rsplit("/", 2)[0]
            if parent_path in interpretation_contexts:
                judgment["parent_context"] = interpretation_contexts[parent_path]
            judgments.append(judgment)
        if isinstance(node.get("claims"), list) and ("result_ref" in node or "plan_ref" in node):
            interpretation_contexts[path] = {
                "path": path,
                "saved": {
                    key: node[key]
                    for key in (
                        "result_ref",
                        "plan_ref",
                        "fact_refs",
                        "contrast_names",
                        "limitations",
                        "unresolved",
                    )
                    if key in node
                },
            }
            if "plan_ref" in node and path.startswith("/task/result/plan_reviews/"):
                context = interpretation_contexts[path]
                context["frozen_binding"] = frozen_binding(task.get("input"))
                context["binding_fields_missing"] = [
                    field
                    for field in BINDING_FIELDS
                    if field not in binding_view(task.get("input"))
                ]
                if context["binding_fields_missing"]:
                    gaps.append(
                        "Original plan review frozen binding missing: "
                        + path
                        + ": "
                        + ", ".join(context["binding_fields_missing"])
                    )
                for index, unresolved in enumerate(node.get("unresolved", [])):
                    judgments.append(
                        {
                            "path": path + "/unresolved/" + str(index),
                            "attribution": "saved_record_not_human_acceptance",
                            "subject": {},
                            "saved": {"explanation": unresolved},
                            "parent_context": context,
                        }
                    )
        for key in ("evidence_refs", "references", "analysis_fact_refs", "fact_refs"):
            if isinstance(node.get(key), list):
                for index, reference in enumerate(node[key]):
                    refs.append((path + "/" + key + "/" + str(index), reference))
        for key in ("reference", "result_ref", "plan_ref"):
            if key in node:
                refs.append((path + "/" + key, node[key]))
    references = []
    for path, reference in refs:
        status = "unresolved"
        if not isinstance(reference, str) or not reference:
            reason = "Malformed saved reference; expected a nonempty string"
        elif reference.startswith("source:"):
            reason = "Source locator retained; live source identity is not checked offline"
        else:
            try:
                _resolve(artifacts, reference)
                status, reason = (
                    "saved_value_located",
                    "Saved value exists; semantic support remains unassessed",
                )
            except (KeyError, IndexError, ValueError, TypeError):
                reason = "Reference cannot be located in the supplied successful saved artifacts"
        references.append(
            {
                "path": path,
                "reference": reference,
                "locator_status": status,
                "source_support": "not_assessed",
                "reason": reason,
            }
        )
        if status == "unresolved":
            gaps.append(f"Reference gap: {reference}: {reason}")
    if not references:
        gaps.append("No evidence references recorded for review")
    report = {
        "format": "grammosaic.offline-review.v1",
        "question": task.get("question"),
        "task_id": task.get("id"),
        "task_version": task.get("version"),
        "resource_versions": {"task": expected, "artifacts": versions},
        "queries": queries,
        "candidates": candidates,
        "passages": passages,
        "agent_judgments_and_limitations": judgments,
        "references": references,
        "gaps": list(dict.fromkeys(gaps)),
        "saved_input": saved,
        "assessment": "Manual review required; no scientific scores or conclusions generated",
    }
    annotations = {
        "format": "grammosaic.offline-review-annotations.v1",
        "task_id": task.get("id"),
        "task_version": task.get("version"),
        "reviewer": "",
        "notes": "",
        "comparison_package": "",
        "comparison_notes": "",
        "items": [],
    }
    for category in ("candidates", "passages", "agent_judgments_and_limitations", "references"):
        for index, _ in enumerate(report[category]):
            annotations["items"].append(
                {
                    "review_item": f"/{category}/{index}",
                    "relevance": None,
                    "source_support": None,
                    "content_correctness": None,
                    "user_experience": None,
                    "notes": "",
                }
            )
    return report, annotations


def _fenced(value: Any) -> list[str]:
    text = json.dumps(value, ensure_ascii=False, indent=2)
    length = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, length + 1)
    return [fence + "json", text, fence, ""]


def _prose(value: Any) -> str:
    # Keep saved prose readable while preventing source Markdown/HTML from becoming controls.
    text = html.escape(str(value), quote=False)
    return re.sub(r"([\\`*_{}\[\]()#+.!|~\-])", r"\\\1", text)


def _paragraphs(value: Any) -> list[str]:
    return ["> " + line if line else ">" for line in _prose(value).splitlines()] + [""]


def render_review(report: dict) -> str:
    lines = ["# Offline human review", ""]
    lines.extend(_paragraphs(report["question"] or "Question missing"))
    lines.extend(
        [
            report["assessment"],
            "",
            "Missing bodies are unread. A located saved value does not establish source support.",
            "",
        ]
    )
    for key, title in (("resource_versions", "Recorded resource versions"), ("queries", "Queries")):
        lines.extend(["## " + title, ""] + _fenced(report[key]))
    lines.extend(["## Candidate definitions", ""])
    for index, candidate in enumerate(report["candidates"]):
        saved = candidate["saved"]
        measurement = saved.get("measurement") or {}
        identity = measurement.get("id", saved.get("id", "ID missing"))
        lines.extend(
            [
                f"### Candidate {index + 1}: " + _prose(saved.get("name", "Name missing")),
                "",
                "ID: " + _prose(identity),
                "",
                "Definition status: " + candidate["definition_status"],
                "",
            ]
        )
        lines.extend(_paragraphs(saved.get("definition") or "Definition missing — unread"))
        metadata = {
            key: saved[key]
            for key in (
                "measurement",
                "database",
                "unit",
                "source_summary",
                "match_note",
                "data_gaps",
                "read_status",
                "evidence_refs",
                "matched_queries",
            )
            if key in saved
        }
        lines.extend(_fenced({"path": candidate["path"], **metadata}))
    lines.extend(["## Saved reading and unread bodies", ""])
    for index, passage in enumerate(report["passages"]):
        block = passage["saved"]
        if not isinstance(block, dict):
            block = {"saved_value": block}
        lines.extend([f"### Passage {index + 1}: " + passage["body_status"], ""])
        body = next(
            (
                block[key]
                for key in ("source_text", "text")
                if isinstance(block, dict)
                and isinstance(block.get(key), str)
                and block[key].strip()
            ),
            None,
        )
        if passage["body_status"] == "saved_body" and body is not None:
            lines.extend(_paragraphs(body))
        else:
            lines.extend(["Unread: no successful saved body is available.", ""])
        metadata = {
            key: value
            for key, value in block.items()
            if key not in {"source_text", "text", "search_text", "semantic_text", "rerank_text"}
        }
        lines.extend(
            _fenced(
                {
                    "artifact_ref": passage["artifact_ref"],
                    "path": passage["path"],
                    "source": passage.get("source"),
                    "relationship": passage.get("relationship"),
                    "source_support": "not_assessed",
                    "original_metadata": metadata,
                }
            )
        )
    lines.extend(["## Recorded Agent judgments and limitations", ""])
    for index, judgment in enumerate(report["agent_judgments_and_limitations"]):
        lines.extend([f"### Judgment {index + 1}", ""])
        local = judgment["saved"]
        for field in ("text", "explanation", "interpretation", "qualification"):
            if isinstance(local.get(field), str):
                lines.extend([field.replace("_", " ").capitalize() + ":", ""])
                lines.extend(_paragraphs(local[field]))
        lines.extend(_fenced(judgment))
    for key, title in (
        ("references", "Reference locations"),
        ("gaps", "Explicit gaps"),
    ):
        lines.extend(["## " + title, ""] + _fenced(report[key]))
    return "\n".join(lines)


def export_review(input_path: Path, output_path: Path, runtime_root: Path) -> Path:
    """Read one saved JSON and create a new package exclusively under own runtime."""
    root, source, destination = runtime_root.resolve(), input_path.resolve(), output_path.resolve()
    if (
        not source.is_relative_to(root)
        or not destination.is_relative_to(root)
        or destination == root
    ):
        raise ValueError(
            "Input and new output directory must be inside this session's runtime_root"
        )
    if destination.exists():
        raise ValueError(
            "Output directory already exists; existing review/annotations must not be overwritten"
        )
    report, annotations = build_review(json.loads(source.read_text(encoding="utf-8")))
    destination.mkdir(parents=True, exist_ok=False)
    for name, content in (
        ("review.json", json.dumps(report, ensure_ascii=False, indent=2) + "\n"),
        ("review.md", render_review(report)),
        ("annotations.json", json.dumps(annotations, ensure_ascii=False, indent=2) + "\n"),
    ):
        with (destination / name).open("x", encoding="utf-8") as stream:
            stream.write(content)
    return destination
