"""Match explicitly supplied CLI usage records to workbench executions, offline."""

import json
from collections import Counter, defaultdict
from dataclasses import dataclass

from grammosaic.assistant.tasks.usage import CODEX_FIELDS

ZERO = (0, 0, 0)


def _counts(values):
    if isinstance(values, dict):
        counts = tuple(values.get(k) for k in CODEX_FIELDS)
        if all(type(n) is int and n >= 0 for n in counts) and counts[1] <= counts[0]:
            return counts


def _difference(end, start):
    return tuple(x - y for x, y in zip(end, start, strict=True))


def _tokens(usage):
    sent, hit, output = usage
    return dict(
        input_tokens=sent, cache_hit_tokens=hit, cache_miss_tokens=sent - hit, output_tokens=output
    )


def _consistent(group):
    """All provided counters must attest the same response order, even across exports."""
    if len({(c is None, t is None) for _, c, t, _ in group}) != 1:
        return False
    # Duplicate exports may be interleaved. A zero delta follows the reading it echoes.
    group.sort(key=lambda item: (item[1] or item[2] or ZERO, item[0] == ZERO))
    previous, within = None, ZERO
    for usage, cumulative, turn, _ in group:
        if cumulative is not None:
            start = _difference(cumulative, usage)
            if min(start) < 0 or start[1] > start[0] or previous not in (None, start):
                return False
            previous = cumulative
        if turn is not None:
            if _difference(turn, within) != usage:
                return False
            within = turn
    return True


@dataclass(frozen=True)
class Turn:
    responses: int
    usage: tuple[int, int, int]
    cumulative: tuple[int, int, int] | None
    compactions: int
    compact_usage: tuple[int, int, int]

    def readings(self, prior_compactions):
        """Transport totals may include compactions or exclude them. Test both exact pairs."""
        yield self.cumulative, _tokens(self.usage)
        if self.cumulative is not None and prior_compactions != ZERO:
            yield (
                _difference(self.cumulative, prior_compactions),
                _tokens(_difference(self.usage, self.compact_usage)),
            )


def _compaction(data, threads, counts):
    record = data.get("latest_token_usage_record") if isinstance(data, dict) else None
    if not isinstance(record, dict):
        counts["unidentified"] += 1
        return
    thread = record.get("thread_id")
    if not isinstance(thread, str) or thread not in threads:
        return
    response = data.get("compaction_response_id")
    usage = _counts(record.get("usage"))
    if (
        not isinstance(response, str)
        or not response
        or record.get("response_id") != response
        or usage is None
    ):
        counts["unconfirmed"] += 1
        return
    return (thread, response), usage, record.get("turn_id")


def _records(paths, counts, *, compactions_only=False):
    for path in paths:
        with path.open("rb") as stream:
            for line in stream:
                if b'"compacted"' not in line and (
                    compactions_only or b'"token_usage_record"' not in line
                ):
                    continue
                try:
                    row = json.loads(line)
                except (ValueError, UnicodeDecodeError):
                    counts["unreadable"] += 1
                    continue
                if isinstance(row, dict):
                    yield row.get("type"), row.get("payload")


def compaction_receipts(paths, selected_threads):
    """Report separately. The same response can already be included in the totals."""
    receipts = {}
    counts = Counter()
    for kind, data in _records(paths, counts, compactions_only=True):
        if kind == "compacted" and (item := _compaction(data, selected_threads, counts)):
            key, usage, turn = item
            if receipts.setdefault(key, (usage, turn)) != (usage, turn):
                receipts[key] = None
    for receipt in receipts.values():
        if receipt is None:
            counts["conflicting"] += 1
        else:
            counts.update(confirmed=1, **_tokens(receipt[0]))
    return {"included_in_totals": False, "observations": counts}


def read_rollouts(paths, selected_threads):
    """Read no message text into the audit. Duplicate or incomplete logs need explicit treatment."""
    receipts = {}
    counts = Counter()
    invalid = set()
    compactions = {}
    for kind, data in _records(paths, counts):
        if kind == "compacted" and (item := _compaction(data, selected_threads, counts)):
            key, usage, turn = item
            if compactions.setdefault(key, (usage, turn)) != (usage, turn):
                compactions[key] = None
        if kind != "token_usage_record":
            continue
        thread = data.get("thread_id") if isinstance(data, dict) else None
        if not isinstance(thread, str) or thread not in selected_threads:
            continue
        turn, response = data.get("turn_id"), data.get("response_id")
        usage = _counts(data.get("usage"))
        if not isinstance(turn, str) or not turn:
            counts["unidentified"] += 1
            continue
        if not isinstance(response, str) or not response or usage is None:
            invalid.add((thread, turn))
            counts["incomplete"] += 1
            continue
        key = thread, response
        cumulative = _counts(data.get("thread_token_usage"))
        turn_total = _counts(data.get("turn_token_usage"))
        if (data.get("thread_token_usage") is not None and cumulative is None) or (
            data.get("turn_token_usage") is not None and turn_total is None
        ):
            invalid.add((thread, turn))
            counts["incomplete"] += 1
            continue
        reading = turn, usage, cumulative, turn_total
        if key not in receipts:
            receipts[key] = reading
        elif receipts[key] != reading:
            prior = receipts[key]
            invalid.update(((thread, turn), (thread, prior[0])))
            counts["conflicting"] += 1
        else:
            counts["duplicates"] += 1
    for key, marker in compactions.items():
        if key not in receipts:
            counts["unpaired_compactions"] += 1
            if marker and isinstance(marker[1], str):
                invalid.add((key[0], marker[1]))
    grouped = defaultdict(list)
    for key, (turn, usage, cumulative, turn_total) in receipts.items():
        thread, _ = key
        if key in compactions and compactions[key] not in ((usage, turn), (usage, None)):
            invalid.add((thread, turn))
            counts["conflicting"] += 1
        if (thread, turn) not in invalid:
            grouped[thread, turn].append((usage, cumulative, turn_total, key in compactions))
    turns = {}
    for key, group in grouped.items():
        if key in invalid:
            continue
        if not _consistent(group):
            counts["inconsistent_turns"] += 1
            continue
        total = tuple(map(sum, zip(*(item[0] for item in group), strict=True)))
        last = group[-1][1]
        compact = [u for u, _, _, marker in group if marker]
        compact_total = tuple(map(sum, zip(*compact, strict=True))) if compact else ZERO
        turns[key] = Turn(len(group), total, last, len(compact), compact_total)
    return turns, counts


def match_rollouts(paths, steps):
    """Join by explicit turn, or by a unique exact end reading AND matching difference."""
    threads = {s["thread"] for s in steps if isinstance(s["thread"], str) and s["thread"]}
    turns, counts = read_rollouts(paths, threads)
    ends = defaultdict(set)
    alternatives = {}
    compacted = defaultdict(lambda: ZERO)
    for key, turn in sorted(turns.items(), key=lambda item: item[1].cumulative or ZERO):
        thread, _ = key
        if turn.cumulative is not None and turn.compactions:
            compacted[thread] = tuple(
                map(sum, zip(compacted[thread], turn.compact_usage, strict=True))
            )
        alternatives[key] = tuple(turn.readings(compacted[thread]))
        for end, _ in alternatives[key]:
            if end is not None:
                ends[thread, end].add(key)
    paired = set()
    interrupted = defaultdict(list)
    for step in steps:
        thread, turn_id = step["thread"], step["turn"]
        if not isinstance(thread, str) or (turn_id is not None and not isinstance(turn_id, str)):
            counts["unresolved"] += 1
            step["model_responses"] = None
            continue
        keys = [(thread, turn_id)] if turn_id else ends[thread, _counts(step["total"])]
        key = next(iter(keys)) if len(keys) == 1 else None
        turn = turns.get(key)
        usage = step["usage"]
        if turn is not None and turn_id and step.get("interrupted") and not usage:
            interrupted[key].append(step)
        elif turn is None or not usage:
            counts["unresolved"] += 1
        elif key in paired:
            counts["repeated_turn"] += 1
        elif not any(
            usage == delta and (end is None or end == _counts(step["total"]))
            for end, delta in alternatives[key]
        ):
            counts["mismatched"] += 1
        else:
            paired.add(key)
            counts["by_turn" if turn_id else "by_counters"] += 1
            counts["model_responses"] += turn.responses
            step["model_responses"] = turn.responses
            step["model_usage"] = _tokens(turn.usage)
            if turn.compactions:
                counts["compaction_responses"] += turn.compactions
                step["compaction_responses"] = turn.compactions
                step["compaction_usage"] = _tokens(turn.compact_usage)
                step["compaction_in_journal"] = usage == step["model_usage"]
            continue
        step["model_responses"] = None
    # A later receipt or another candidate takes precedence over attribution.
    # Report the observed prefix separately. It cannot establish the final cost.
    for key, candidates in interrupted.items():
        if len(candidates) != 1 or key in paired:
            counts["unresolved"] += len(candidates)
            continue
        step, = candidates
        step["partial_responses"] = turns[key].responses
        step["partial_usage"] = _tokens(turns[key].usage)
        counts["partial_turns"] += 1
        paired.add(key)
    counts["unpaired_rollout_turns"] = len(turns) - len(paired)
    return counts
