"""Normalize returned native web observations without treating model prose as evidence."""

import hashlib
import json

from grammosaic.app.evidence.references import web_reading_metadata, web_reading_purpose
from grammosaic.research.bibliography import web_source


def _hash(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def web_artifacts(response, *, research_id, evidence=None, resources=None):
    """Issue stable receipts for actual URLs, preserving observation and reading scope."""
    observations = []
    # The workbench receives CLI events, not the model's internal page contents.
    # Keep them outside Responses output: that array is also used to replay calls.
    for event in response.get("web_calls", ()):
        kind = event["action"]
        action = {k: event[k] for k in ("query", "queries", "url", "pattern") if event.get(k)}
        call = {"id": event["id"], "status": "completed", "action": {"type": kind, **action}}
        for source in event["sources"]:
            scope = "search_snippet" if kind == "search" else "citation_only"
            observations.append((call, source, scope))
    for call in response.get("output", []):
        if call.get("type") != "web_search_call" or call.get("status") != "completed":
            continue
        action = call.get("action") or {}
        if action.get("type") == "search":
            for source in action.get("sources", []):
                observations.append((call, source, "search_snippet"))
        elif action.get("type") in {"open_page", "open", "read"}:
            page = call.get("page") or {}
            observations.append(
                (call, {**page, "url": page.get("url") or action.get("url")}, "page_read")
            )
    seen = {source.get("url") for _, source, _ in observations}
    for item in response.get("output", []):
        if item.get("type") != "message":
            continue
        annotations = list(item.get("annotations") or [])
        for part in item.get("content", []):
            annotations.extend(part.get("annotations") or [])
        for citation in annotations:
            if citation.get("type") == "url_citation" and citation.get("url") not in seen:
                observations.append((None, citation, "citation_only"))
                seen.add(citation.get("url"))
    results = []
    response_identity = response.get("id") or _hash(response)
    for call, source, scope in observations:
        url = source.get("url")
        address = web_source(url, source.get("title"))
        if not address:
            continue
        content = {
            key: source[key]
            for key in (("summary", "snippet", "text", "content") if scope == "search_snippet"
                        else ("snippet", "text", "content"))
            if isinstance(source.get(key), str) and source[key].strip()
        }
        if scope == "citation_only":
            content = {}
        reading = {
            "scope": scope if content else "citation_only",
            # Returned text may be an excerpt. The native receipt does not certify
            # that a whole page body was delivered to this application.
            "full_text_available": False,
            "call_id": call.get("id") if call else None,
            "call_status": call.get("status") if call else None,
            "action": (call.get("action") or {}).get("type") if call else None,
        }
        if scope == "search_snippet" and content:
            reading["text_origins"] = {
                key: "search_service_summary" if key == "summary" else "search_result_excerpt"
                for key in content
            }
        identity = {
            "response_id": response_identity,
            "call_id": reading["call_id"],
            "url": url,
            "reading": reading,
            "content": content,
            "title": source.get("title"),
        }
        results.append(
            {
                "tool": "literature.web",
                "status": "ok",
                "research_id": research_id,
                "evidence": evidence,
                "resource_versions": resources or {},
                "result_ref": "web-result:" + _hash(identity),
                "input": {
                    "url": url,
                    "call_id": reading["call_id"],
                    **({"query": call["action"]["query"]} if call and call.get("action", {}).get("query") else {}),
                    "action": {
                        key: value
                        for key, value in (call.get("action", {}) if call else {}).items()
                        if key != "sources"
                    },
                },
                "data": {
                    "value": {
                        "source": address,
                        "reading": reading,
                        "content": content,
                    }
                },
                "error": None,
            }
        )
    return results


def web_index(result):
    value = result["data"]["value"]
    kind, answers = web_reading_purpose(value)
    return {
        "reading_kind": kind, "answers": answers,
        "result_ref": result["result_ref"],
        "tool": "literature.web",
        "status": result["status"],
        "source": value["source"],
        "reading": web_reading_metadata(value),
    }


def observed_reference(results, reference):
    """Resolve a URL used during this CLI step before a local handle could be issued."""
    if not reference.startswith(("https://", "http://")):
        return reference
    from grammosaic.assistant.tools.types import ToolFailure

    candidates = {}
    for ref, item in results.items():
        if item.get("tool") != "literature.web" or item.get("status") != "ok":
            continue
        value = item["data"]["value"]
        if value["source"]["url"] == reference:
            # Duplicate events in a single step can represent the same observed facts.
            key = _hash([value["source"], value["content"], value["reading"]["scope"]])
            candidates[key] = ref
    if len(candidates) == 1:
        return next(iter(candidates.values()))
    if candidates:
        raise ToolFailure("invalid_reference", "Choose one saved reading for this URL: "
                          + ", ".join(candidates.values()))
    raise ToolFailure("invalid_reference", "Use an observed URL or a saved reading reference.")
