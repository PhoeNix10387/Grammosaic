"""Count source observations separately from their uses in a matched table."""

from collections import Counter

from research_methods.contributions import Contributions

from grammosaic.errors import InvalidInputError


def outcome_key(member, column):
    return member["object_keys"][column], member["observation_ids"][column]


def contribution_summary(members, column):
    """One observation can appear on multiple rows, even with different exposures."""
    counts = Counter(outcome_key(row, column) for row in members)
    return {
        "original_observations": len(counts),
        "reused_observations": sum(n > 1 for n in counts.values()),
        "most_contributions": max(counts.values(), default=0),
    }


def exposure_axis(sample, *, weights=None):
    """Bind a proposed joint exposure to the mounted, frozen outcome identities.

    Keys for optional relative weights are (language_key, society_key). The
    paired member order is the predictor order. No response is copied.
    """
    target = sample.get("comparison") or {}
    if not target.get("joint_exposure"):
        raise InvalidInputError(
            "State how the sources jointly inform one outcome before projection."
        )
    column = target["outcome_id"]
    keys, observations, owners, outcomes = [], {}, {}, {}
    for row in sample["members"]:
        key = row["language_key"]
        origin = outcome_key(row, column)
        value = row["values"][column]
        if key is None or row["society_key"] is None:
            raise InvalidInputError("Use the contributing language and society records.")
        if (
            observations.setdefault(key, origin) != origin
            or owners.setdefault(origin, key) != key
            or outcomes.setdefault(key, value) != value
        ):
            raise InvalidInputError("Use one identified outcome per language before aggregation.")
        keys.append((key, row["society_key"]))
    if not keys:
        raise InvalidInputError("No matched observations for this exposure.")
    if weights is not None and set(keys) != set(weights):
        raise InvalidInputError(
            "Supply weights for exactly the selected language and society pairs."
        )
    return Contributions.align(keys, weights=weights), outcomes
