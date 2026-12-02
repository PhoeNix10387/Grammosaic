"""Search overlap is exact, segment-local and separate from full evidence reads."""

import json
from copy import deepcopy

import pytest

from grammosaic.assistant.tasks.session import SessionPrompt
from grammosaic.assistant.workflows.search_feedback import SearchOverlap

TEXT = "This is the same visible discovery excerpt, with its important qualification. " * 6


def search(ref="E1", *, tool="web.search", text=TEXT, **updates):
    row = {
        "title": "Research",
        "url": "https://source.test/book?edition=1#page4",
        "date": "2020",
        "snippet": text,
        "rank": 1,
        "score": 0.9,
        "source_ref": ref + "#/data/items/0",
        **updates,
    }
    data = {"items": [row]}
    if tool.startswith("literature."):
        row.pop("url")
        row.pop("date")
        row["excerpt"] = row.pop("snippet")
        row.update(source_index=0, pages=[4], section=["Argument"])
        data.update(
            view="passage_matches",
            sources=[
                {
                    "work_id": "work",
                    "document_id": "edition-1",
                    "year": 2020,
                    "title": "Research",
                    "priority": "P1",
                }
            ],
        )
    return {"tool": tool, "status": "ok", "result_ref": ref, "data": data}


@pytest.mark.parametrize("tool", ["web.search", "literature.keyword", "literature.hybrid"])
def test_same_pending_batch_reuses_text_and_preserves_current_identity_and_ranking(tool):
    overlap = SearchOverlap()
    first, second = search(tool=tool), search("E2", tool=tool, rank=2, score=0.7)
    original = deepcopy(second)
    assert overlap.project(first) is first
    row = overlap.project(second)["data"]["items"][0]
    assert row["same_excerpt_as"] == "E1#/data/items/0"
    assert row["rank"] == 2 and row["score"] == 0.7
    assert row["source_ref"] == "E2#/data/items/0"
    assert "snippet" not in row and "excerpt" not in row
    assert second == original
    overlap.consumed()
    later_result = overlap.project(search("E3", tool=tool))
    later = later_result["data"]["items"][0]
    assert later_result["data"]["seen_excerpt_indices"] == [0]
    assert "same_excerpt_as" not in later
    assert later.get("excerpt", later.get("snippet")) == TEXT


@pytest.mark.parametrize(
    "change",
    ["excerpt", "url_fragment", "url_parameter", "year", "edition", "location", "qualification"],
)
def test_changed_scientific_identity_or_visible_wording_is_not_overlap(change):
    tool = "literature.keyword" if change in {"year", "edition", "location"} else "web.search"
    overlap = SearchOverlap()
    overlap.project(search(tool=tool))
    result = search("E2", tool=tool)
    row = result["data"]["items"][0]
    if change == "excerpt":
        row["snippet"] += "A new observation."
    elif change == "url_fragment":
        row["url"] += "1"
    elif change == "url_parameter":
        row["url"] = row["url"].replace("edition=1", "edition=2")
    elif change == "year":
        result["data"]["sources"][0]["year"] = 2021
    elif change == "edition":
        result["data"]["sources"][0]["document_id"] = "edition-2"
    elif change == "location":
        row["pages"] = [5]
    else:
        row["qualification"] = "Unverified attribution"
    assert overlap.project(result) is result


def test_short_text_keeps_its_words_and_explicit_detail_reads_never_participate():
    overlap = SearchOverlap()
    overlap.project(search(text="Short"))
    short = overlap.project(search("E2", text="Short"))["data"]["items"][0]
    assert short["snippet"] == "Short"
    for tool in ("web.fetch", "literature.read", "evidence.result"):
        read = search("E3", tool=tool, text="Short")
        assert overlap.project(read) is read
    failed = {**search("E4", text="Short"), "status": "error"}
    assert overlap.project(failed) is failed


def append(prompt, ref, **kwargs):
    call = {
        "type": "function_call",
        "name": "web__search",
        "call_id": ref,
        "arguments": json.dumps({"query": ref}),
    }
    # Calls in one native response are extended together by the host.
    prompt.exchanges.append(call)
    prompt.append_output(ref, search(ref, **kwargs))
    return json.loads(prompt.exchanges[-1]["output"])


def test_consumption_handoff_and_fresh_segment_do_not_claim_invisible_text():
    prompt = SessionPrompt({}, [], None)
    append(prompt, "E1")
    second = append(prompt, "E2")
    assert "snippet" not in second["data"]["items"][0]
    captured = deepcopy(prompt.exchanges)
    prompt.handoff(0, [], "task", 1)
    assert "snippet" not in json.loads(prompt.exchanges[-1]["output"])["data"]["items"][0]
    assert prompt.exchanges == captured
    prompt.extend(
        [
            {
                "type": "function_call",
                "name": "web__search",
                "call_id": "E3",
                "arguments": '{"query":"a new independent search"}',
            }
        ]
    )
    prompt.append_output("E3", search("E3"))
    latest = json.loads(prompt.exchanges[-1]["output"])["data"]["items"][0]
    assert latest["snippet"] == TEXT and "same_excerpt_as" not in latest
    assert json.loads(prompt.exchanges[-1]["output"])["data"]["seen_excerpt_indices"] == [0]
    start = len(prompt.exchanges) - 2
    prompt.handoff(start, [], "task", 1)
    latest = json.loads(prompt.exchanges[-1]["output"])["data"]["items"][0]
    assert latest["snippet"] == TEXT and "same_excerpt_as" not in latest
    assert "seen_excerpt_indices" not in json.loads(prompt.exchanges[-1]["output"])["data"]
    fresh = SearchOverlap()
    assert fresh.project(search("E4")) == search("E4")


def test_same_list_overlap_keeps_both_ranks_and_literature_new_excerpt_is_new():
    overlap = SearchOverlap()
    result = search()
    result["data"]["items"].append(
        {**result["data"]["items"][0], "rank": 2, "source_ref": "E1#/data/items/1"}
    )
    projected = overlap.project(result)["data"]["items"]
    assert len(projected) == 2 and projected[1]["rank"] == 2
    assert projected[1]["same_excerpt_as"] == "E1#/data/items/0"
    assert "snippet" not in projected[1]
    overlap = SearchOverlap()
    overlap.project(search(tool="literature.keyword"))
    result = search("E2", tool="literature.hybrid")
    result["data"]["items"][0]["excerpt"] += "Different sentence selected by this query."
    assert overlap.project(result) is result
    unversioned = search("E3", tool="literature.hybrid")
    unversioned["data"]["sources"][0].pop("document_id")
    assert overlap.project(unversioned) is unversioned


def test_handoff_preserves_failed_search_with_null_data():
    overlap = SearchOverlap()
    failed = {
        "tool": "web.search",
        "status": "error",
        "data": None,
        "error": {"code": "unavailable", "message": "Actual failure"},
    }
    message = {"type": "function_call_output", "call_id": "failed", "output": json.dumps(failed)}
    assert overlap.rebuild([message]) == [message]


def test_later_fresh_excerpt_can_anchor_another_hit_in_its_own_batch():
    overlap = SearchOverlap()
    overlap.project(search("E1"))
    overlap.consumed()
    fresh = overlap.project(search("E2"))
    assert fresh["data"]["items"][0]["snippet"] == TEXT
    repeated = overlap.project(search("E3"))
    assert "snippet" not in repeated["data"]["items"][0]
    assert repeated["data"]["items"][0]["same_excerpt_as"] == "E2#/data/items/0"


def test_handoff_with_no_retained_search_does_not_decode_unrelated_receipts(monkeypatch):
    overlap = SearchOverlap()
    overlap.project(search())
    def unexpected(*args):
        pytest.fail("unrelated tool output decoded during search handoff")
    monkeypatch.setattr(json, "loads", unexpected)
    messages = [
        {"type": "function_call", "name": "code__artifact", "call_id": "plot"},
        {"type": "function_call_output", "call_id": "plot", "output": "large unrelated observation"},
    ]
    assert overlap.rebuild(messages) is messages
    assert not overlap.known and not overlap.pending
