"""Independent checks of the fixed, strict and conditional categorical forecasts."""

from collections import defaultdict
from statistics import mean

from .social_background import FIXED, LANGUAGE, SOCIAL


def check_masks(combined, social):
    """Only the candidate set may change in the language-background comparison."""
    for left, right in zip(combined["folds"], social["folds"], strict=True):
        for field in ("seed", "fold", "train", "test", "purged", "no_training_peer"):
            assert left[field] == right[field], field
        a, b = left["selection"], right["selection"]
        for field in ("folds", "not_tested", "baseline_supported_count", "baseline_loss"):
            assert a[field] == b[field], field
        assert [s for s in a["candidate_scores"] if s["predictor"] in SOCIAL] == b[
            "candidate_scores"
        ]
    for left, right in zip(combined["cases"], social["cases"], strict=True):
        for field in ("unit_id", "seed", "fold", "base", "y"):
            assert left[field] == right[field], field


def _forecast(data, train, columns, y):
    """Independently count the event among matching original societies."""
    cells = defaultdict(list)

    def group(uid):
        return tuple(data[uid][k] for k in columns)

    for uid in train:
        key = group(uid)
        if None not in key:
            cells[key].append(y[uid])
    predictions = {cell: mean(events) for cell, events in cells.items() if len(events) >= 2}
    return lambda uid: predictions.get(group(uid))


def check_forecasts(rows, result):
    """Check masks, support and probabilities, then report the overall training control."""
    spec = result["design"]
    target = spec["target"]
    data = {row["unit_id"]: row for row in rows}
    y = {uid: int(row[target] == spec["event"]) for uid, row in data.items() if row[target]}
    all_works = spec["isolation"] == "all"

    def publications(uid):
        row = data[uid]
        assert row["publications"][target]
        cols = [target, FIXED, *SOCIAL]
        if all_works:
            cols.extend(k for k in LANGUAGE if row[k] is not None)
            assert all(row["publications"][k] for k in cols if row[k] is not None)
        return {(k in LANGUAGE, work) for k in cols for work in row["publications"][k]}

    seen = set()
    cases = iter(result["cases"])
    control, paired, supported = [], [], set()
    for fold in result["folds"]:
        train, test = fold["train"], fold["test"]
        assert not set(train).intersection(test)
        for field in {"language", *spec["outer"]["blocks"]}:
            assert {data[i][field] for i in train}.isdisjoint(data[i][field] for i in test)
        for field in spec["outer"]["within"]:
            assert {data[i][field] for i in train} >= {data[i][field] for i in test}
        works = set().union(*(publications(uid) for uid in train))
        assert all(works.isdisjoint(publications(uid)) for uid in test)
        overall = mean(y[i] for i in train) if train else None
        fold["training_prevalence"] = overall
        selection = fold["selection"]
        base = _forecast(data, train, [FIXED], y)
        strict = _forecast(data, train, selection["selected_predictors"], y)
        added = selection["added"]
        extra = _forecast(data, train, [FIXED, added], y) if added else None
        for uid in test:
            key = fold["seed"], uid
            assert key not in seen
            seen.add(key)
            case = next(cases)
            assert (case["seed"], case["unit_id"]) == key and case["fold"] == fold["fold"]
            assert case["y"] == y[uid] and case["base"] == base(uid)
            assert case["strict"] == strict(uid)
            expected = base(uid)
            if expected is None:
                source = "unsupported"
            elif extra is None:
                source = "no_selection"
            elif extra(uid) is None:
                source = "fallback"
            else:
                source = "expanded"
                expected = extra(uid)
            assert case["source"] == source and case["point"] == expected
            if overall is not None:
                error = overall - y[uid]
                control.append(error)
                supported.add(uid)
                if base(uid) is not None:
                    paired.append(error**2 - (base(uid) - y[uid]) ** 2)
    assert next(cases, None) is None
    for row in result["withheld"]:
        key = row["seed"], row["unit_id"]
        assert key not in seen
        seen.add(key)
    assert seen == {(seed, uid) for seed in spec["seeds"] for uid in data}
    return dict(
        scored=len(control),
        distinct_scored=len(supported),
        bias=mean(control) if control else None,
        brier=mean(error**2 for error in control) if control else None,
        paired=len(paired),
        paired_change=mean(paired) if paired else None,
    )
