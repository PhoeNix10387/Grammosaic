"""Select from the current feasible set; release an answer only after a decision."""

from itertools import combinations
from random import Random

from research_methods.identification import Unknown, configurations
from research_methods.verification import Check, Finding, Verification

from .populations import stream

NAMES = ("a", "b", "c", "d", "e", "f")
SOURCES = {
    "s0": "a",
    "s1": "b",
    "s2": "ab",
    "s3": "c",
    "s4": "cd",
    "s5": "e",
    "s6": "f",
    "s7": "ef",
}
STATUS = ("adopted", "unavailable", "conflict", "uncertain")


def rule(case, c):
    def score(d):
        y = sum(w * d[k] for w, k in zip(c, NAMES, strict=True))
        if case == "joint":
            y += 12 * (d["a"] != d["d"]) - 8 * (d["b"] != d["e"])
        return y

    return score


def select(state, choices, arm, left, priority, sparsity):
    if arm == "random":
        return min(choices, key=priority.get)

    def single(s):
        return state.assess(choices[s])["guaranteed_gain"]

    if arm == "sparse":
        return min(choices, key=lambda s: (sparsity[s], priority[s]))
    if arm == "single" or left == 1:
        return min(choices, key=lambda s: (-single(s), priority[s]))

    # A two-lookup horizon, recomputed even if the previous lookup failed.
    def pair_key(pair):
        first, second = pair
        report = state.assess(choices[first], choices[second])
        return (
            -report["guaranteed_gain"],
            min(priority[x] for x in pair),
            max(priority[x] for x in pair),
        )

    best = min(combinations(choices, 2), key=pair_key)
    return min(best, key=lambda s: (-single(s), priority[s]))


def experiment(phase, case, i):
    rng = Random(stream(phase, case, i, "actions"))
    hidden = Random(stream(phase, case, i, "hidden"))
    weights = [rng.choice([-1, 1]) * rng.randint(1, 6) for _ in NAMES]
    score = rule(case, weights)
    facts = dict(zip(NAMES, hidden.choices([0, 1], k=len(NAMES)), strict=True))
    status = {k: hidden.choices(STATUS, [70, 14, 9, 7])[0] for k in SOURCES}
    sparse = {k: rng.randint(1, 5) for k in SOURCES}
    priority = {k: rng.random() for k in SOURCES}
    unknown = [Unknown(k, "missing", (0, 1), [j]) for j, k in enumerate(NAMES)]
    domain = configurations(
        unknown, score, target="contrast", assumptions="eligible binary records"
    )
    trials = {}
    for arm in ("random", "sparse", "single", "joint"):
        state = Verification(domain)
        choices = {s: Check(s, tuple(keys)) for s, keys in SOURCES.items()}
        trace = []
        for left in (3, 2, 1):
            s = select(state, choices, arm, left, priority, sparse)
            action = choices.pop(s)
            report = state.assess(action)
            found = {k: facts[k] for k in action.keys} if status[s] == "adopted" else {}
            state = state.revise(Finding(s, status[s], "simulated reading", found, s))
            after = state.assess(action)["before"]
            trace.append(
                dict(
                    source=s,
                    return_state=status[s],
                    facts=found,
                    expected_min_if_resolved=report["guaranteed_gain"],
                    after=after,
                )
            )
        trials[arm] = trace
    return dict(
        i=i,
        case=case,
        weights=weights,
        sparse=sparse,
        tie=priority,
        truth=facts,
        access=status,
        sources=SOURCES,
        trials=trials,
    )
