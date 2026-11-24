"""Measure synthetic candidate snapshot publication; no SQLite/GPU/provider workload."""

import argparse
import json
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace

from grammosaic.assistant.tools.types import digest
from grammosaic.assistant.variables.discovery import publish_candidate_group
from grammosaic.assistant.workflows.contracts import Candidate, CandidateGroup, QueryBranch
from grammosaic.config import ResourceConfig


def measure(count=100, duplicate_repeats=5):
    branch = QueryBranch(
        id="synthetic", concept="Synthetic concept", rationale="Replay", queries=["q"]
    )
    candidates = [
        Candidate(
            measurement={"id": f"synthetic:{i}", "sha256": f"synthetic-hash-{i}"},
            name=str(i),
            database="synthetic",
            unit="language",
            definition="Definition. " * 200,
            card={"id": f"synthetic:{i}", "text": "Source context. " * 200},
            source_summary="Synthetic source description",
            match_note="Unassessed",
            read_status="unread",
        )
        for i in range(count)
    ]
    group = CandidateGroup(
        branch=branch, candidates=candidates, status="partial", gaps=["Unread tail"]
    )
    stages = [group.model_copy(deep=True)]
    for candidate in group.candidates[:10]:
        candidate.read_status = "read"
        candidate.match_note = "Card read; assessment pending"
        stages.append(group.model_copy(deep=True))
    for candidate in group.candidates[:10]:
        candidate.match_note = "Synthetic complete judgment; not scientifically accepted"
    stages.append(group.model_copy(deep=True))
    sequence = [stage for stage in stages for _ in range(duplicate_repeats)]
    results = {}
    final = []
    for mode in ("baseline", "deduplicated"):
        metrics = {"events": 0, "payload_bytes": 0, "checks": 0}
        last = None
        ctx = SimpleNamespace()

        def check(ctx, counts=metrics):
            counts["checks"] += 1

        def emit(kind, payload, counts=metrics):
            nonlocal last
            counts["events"] += 1
            counts["payload_bytes"] += len(json.dumps(payload, ensure_ascii=False).encode())
            last = digest(payload)
            return True

        tools = SimpleNamespace(check=check)
        started = perf_counter()
        for stage in sequence:
            if mode == "baseline":
                tools.check(ctx)
                emit("candidate_group", stage.model_dump())
            else:
                publish_candidate_group(tools, ctx, emit, stage)
        metrics["elapsed_seconds"] = perf_counter() - started
        results[mode] = metrics
        final.append(last)
    return {
        "scenario": {
            "candidates": count,
            "distinct_stages": len(stages),
            "repeats": duplicate_repeats,
        },
        **results,
        "final_payloads_equal": final[0] == final[1],
        "limits": "Synthetic publication and JSON serialization only; no actual SQLite, provider, "
        "retrieval, scientific suitability or user-experience performance acceptance.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(ResourceConfig().runtime_root.resolve()):
        parser.error("Output must be inside this session's runtime_root")
    report = measure()
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
