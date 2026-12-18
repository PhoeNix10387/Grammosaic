"""Evaluate imperfect lookups against shared potential replies, without writing observations."""

import gzip
import json
import sys
from functools import cache
from itertools import product
from pathlib import Path
from statistics import mean, stdev

import numpy as np
from research_methods.identification import Unknown, configurations
from research_methods.method_references import method_references
from research_methods.verification import Check, SourceModel, Verification

from .social_background import seed

N = 2500
BUDGET = 6
KEYS = "abcdef"
SOURCES = {
    name: SourceModel(Check(name, tuple(facts), cost), access, accuracy)
    for name, facts, cost, access, accuracy in (
        ("A", "a", 1, 0.9, 0.72),
        ("B", "b", 1, 0.8, 0.9),
        ("C", "c", 1, 0.7, 0.9),
        ("D", "d", 1, 0.8, 0.8),
        ("E", "ad", 3, 0.9, 0.97),
        ("F", "bce", 2, 0.6, 0.92),
        ("G", "ef", 2, 0.95, 0.95),
    )
}
RULES = ("random", "width", "risk")


def score(d):
    a, b, c, e1, e2, f = (d[k] for k in KEYS)
    return 3 * a + 2 * b + c - 2 * e1 - e2 - f + 4 * (a != e1) - 2


RECORD = Verification(
    configurations(
        [Unknown(k, "missing", [0, 1], [i]) for i, k in enumerate(KEYS)],
        score,
        target="synthetic interacting contrast",
        assumptions="all six facts binary and feasible",
    )
)
PRIOR = RECORD.uncertain(model="equiprobable independent binary outcomes", weight=lambda _: 1)


def prepare(i):
    """Only the scoring host knows the truth and the potential replies."""
    rng = np.random.default_rng(seed(f"gm-check-1/{i}"))
    hidden = dict(zip(KEYS, rng.integers(2, size=6).tolist(), strict=True))
    responses = {}
    for name, s in SOURCES.items():
        keys = s.check.keys
        answer = {k: hidden[k] for k in keys}
        if rng.random() >= s.availability:
            answer = None
        elif rng.random() >= s.accuracy:
            other = [x for x in product([0, 1], repeat=len(keys)) if x != tuple(answer.values())]
            answer = dict(zip(keys, other[rng.integers(len(other))], strict=True))
        responses[name] = answer
    return hidden, responses, rng


@cache
def width(name):
    # All likelihoods in this experiment are positive. No report can eliminate a
    # possibility, so the current hard set never changes. Only affordability changes.
    action = SOURCES[name].check
    return float(RECORD.assess(action)["guaranteed_gain"]) / action.cost


def consult(rule, lookup, rng):
    state, left, actions = PRIOR, BUDGET, []
    remaining = list(SOURCES)
    while options := [k for k in remaining if SOURCES[k].check.cost <= left]:
        if rule == "random":
            priorities = {}
            chosen = options[rng.integers(len(options))]
        else:
            priorities = {
                k: (width(k) if rule == "width" else state.assess(SOURCES[k])["per_cost"])
                for k in options
            }
            chosen = max(priorities, key=priorities.get)
        source = SOURCES[chosen]
        answer = lookup(chosen)
        left -= source.check.cost
        remaining.remove(chosen)
        state = state.suppose(source, answer)
        actions.append(
            dict(
                source=chosen,
                scores=priorities,
                reply=answer,
                left=left,
                estimate=state.estimate,
                risk=state.risk,
            )
        )
    return actions


def observe(actions, hidden):
    """Independent recomputation from the likelihood of the obtained answers."""
    domain = list(product([0, 1], repeat=6))
    probs = np.ones(64)
    values = np.array(
        [3 * a + 2 * b + c - 2 * d - e - f + 4 * (a != d) - 2 for a, b, c, d, e, f in domain]
    )
    hard = np.ones(64, dtype=bool)
    found, wrong = 0, 0
    for action in actions:
        s = SOURCES[action["source"]]
        reply = action["reply"]
        if reply is not None:
            found += 1
            wrong += int(any(hidden[k] != v for k, v in reply.items()))
            matches = np.array(
                [all(row[KEYS.index(k)] == v for k, v in reply.items()) for row in domain]
            )
            hard &= matches
            probs *= np.where(matches, s.accuracy, (1 - s.accuracy) / (2 ** len(reply) - 1))
        p = probs / probs.sum()
        mu = p @ values
        assert abs(action["estimate"] - mu) < 1e-10
        assert abs(action["risk"] - p @ (values - mu) ** 2) < 1e-10
    return dict(
        cost=BUDGET - actions[-1]["left"],
        lookups=len(actions),
        found=found,
        unavailable=len(actions) - found,
        wrong=wrong,
        conflict=int(not hard.any()),
        excluded=int(bool(wrong)),
        risk=actions[-1]["risk"],
        error2=(actions[-1]["estimate"] - score(hidden)) ** 2,
    )


def describe(values):
    return dict(n=len(values), mean=mean(values), mcse=stdev(values) / len(values) ** 0.5)


def run(root):
    results = []
    with gzip.open(root / "source-trials.jsonl.gz", "wt") as archive:
        for i in range(N):
            truth, replies, rng = prepare(i)
            trace = {}
            for rule in RULES:
                actions = consult(rule, replies.__getitem__, rng)
                trace[rule] = dict(actions=actions, scores=observe(actions, truth))
            results.append({k: v["scores"] for k, v in trace.items()})
            archive.write(
                json.dumps(dict(i=i, truth=truth, potential=replies, rules=trace), allow_nan=False)
                + "\n"
            )
            if (i + 1) % 500 == 0:
                print("paired problems", i + 1, flush=True)
    summary = {
        rule: {k: describe([r[rule][k] for r in results]) for k in results[0][rule]}
        for rule in RULES
    }
    for base in ("random", "width"):
        summary[f"risk_minus_{base}"] = describe(
            [r["risk"]["error2"] - r[base]["error2"] for r in results]
        )
    summary["initial_risk"] = PRIOR.risk
    summary["assumptions"] = {name: PRIOR.assess(s) for name, s in SOURCES.items()}
    summary["width_per_cost"] = {name: width(name) for name in SOURCES}
    summary["references"] = method_references("value-of-information", "partial-identification")
    (root / "source-results.json").write_text(json.dumps(summary, indent=2, allow_nan=False))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
