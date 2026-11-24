"""Read fixed-tier supervisor status files without processes or writable stores."""

import json
from pathlib import Path


def check(run):
    run = Path(run)
    manifest = json.loads((run / "manifest.json").read_text())
    tiers = sorted({entry["tier"] for entry in manifest["files"]})
    states, alerts = {}, []
    for tier in tiers:
        if tier not in {"standard", "advanced"}:
            raise ValueError("Unknown parse tier: " + tier)
        path = run / tier / "status.json"
        status = json.loads(path.read_text()) if path.exists() else {"state": "pending"}
        state = status["state"]
        expected = {entry["document_id"] for entry in manifest["files"] if entry["tier"] == tier}
        if state == "complete" and (
            set(status.get("complete", [])) != expected
            or len(status.get("complete", [])) != len(expected)
            or status.get("failed") != []
            or status.get("remaining") != 0
        ):
            state = "blocked_invalid_complete_status"
        states[tier] = state
        if state not in {"pending", "starting", "running", "complete"}:
            alerts.append({"tier": tier, "state": state, "failed": status.get("failed", [])})
    return {
        "lanes": states,
        "alerts": alerts,
        "all_succeeded": all(state == "complete" for state in states.values()),
        "all_lanes_terminal": all(
            state not in {"pending", "starting", "running"} for state in states.values()
        ),
    }
