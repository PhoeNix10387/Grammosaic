"""Recognize an ineffective repetition without limiting research steps or corrections."""

from weakref import ref

from grammosaic.assistant.tools.types import IssuedObservation, digest


def _observation_fingerprint(identity, value, memo):
    # References may depend on normalized inputs or unrelated research state. Reuse
    # the actual fingerprint only for the exact dispatcher-issued observation.
    issued = memo is not None and isinstance(value, IssuedObservation)
    if issued:
        previous = memo.get(identity)
        if previous is not None and previous[0]() is value:
            return previous[1]
    fingerprint = digest(
        [value.get("tool"), value.get("input"), value.get("data"), value.get("status")]
    )
    if issued:
        memo[identity] = (ref(value), fingerprint)
    return fingerprint


def failure_signature(attempt, feedback, ctx, *, tools, skills, observation_fingerprints=None):
    error = feedback.get("error") or {}
    failure = {
        "code": error.get("code") or feedback.get("status"),
        "message": error.get("message") or feedback.get("diagnostic"),
    }
    # Failed calls, aliases, timestamps and display navigation are not new evidence.
    # Successful observations retain their actual inputs and values, including a
    # changed owned job state. A new source read therefore permits reconsideration.
    observations = {
        _observation_fingerprint(identity, value, observation_fingerprints)
        for identity, value in ctx.results.items()
        if value.get("status") in {"ok", "no_matches"}
    }
    state = {
        key: value
        for key, value in ctx.research.items()
        if key not in {"view", "view_version", "version", "updated_at", "discussion_references"}
    }
    return digest([attempt, failure, state, sorted(observations), tools, sorted(skills)])
