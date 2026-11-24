"""Source definitions, read reuse and snapshots for bounded variable discovery."""

from grammosaic.assistant.tools.types import digest


def definition(card):
    p = card.get("parameter", {})
    text = (
        card.get("description")
        or card.get("definition")
        or p.get("Description")
        or p.get("description")
    )
    return str(text or "")


def publish_candidate_group(tools, ctx, emit, group):
    tools.check(ctx)
    payload = group.model_dump()
    fingerprint = digest(payload)
    previous = getattr(ctx, "_candidate_snapshots", None)
    if previous is None:
        previous = ctx._candidate_snapshots = {}
    if previous.get(group.branch.id) == fingerprint:
        return
    # Only an explicit successful commit permits suppressing a subsequent copy.
    if emit("candidate_group", payload) is True:
        previous[group.branch.id] = fingerprint
