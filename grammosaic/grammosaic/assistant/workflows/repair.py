"""Recognize an ineffective repetition without limiting research steps or corrections."""

from grammosaic.assistant.tools.types import digest


def failure_signature(attempt, feedback, ctx, *, tools, skills):
    error = feedback.get("error") or {}
    failure = {
        "code": error.get("code") or feedback.get("status"),
        "message": error.get("message") or feedback.get("diagnostic"),
    }
    # Failed calls, aliases, timestamps and display navigation are not new evidence.
    # Successful observations retain their actual inputs and values, including a
    # changed owned job state. A new source read therefore permits reconsideration.
    observations = {
        digest([value.get("tool"), value.get("input"), value.get("data"), value.get("status")])
        for value in ctx.results.values()
        if value.get("status") in {"ok", "no_matches"}
    }
    state = {
        key: value
        for key, value in ctx.research.items()
        if key not in {"view", "version", "updated_at", "discussion_references"}
    }
    return digest([attempt, failure, state, sorted(observations), tools, sorted(skills)])
