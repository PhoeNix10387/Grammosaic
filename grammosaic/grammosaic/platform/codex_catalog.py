"""Project a permitted menu onto the last definition the same thread has received."""

import json
from hashlib import sha256


def _encode(value):
    # Structural Python equality alone cannot distinguish true, 1, and 1.0.
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def fingerprints(tools):
    return {
        tool["name"]: sha256(_encode(tool).encode()).hexdigest()
        for tool in tools or ()
        if tool.get("type") == "function"
    }


def _fields(tool):
    return sorted(tool.get("parameters", {}).get("properties", {}))


def profiles(catalog, tools, fingerprints):
    """Index only unambiguous menus the model actually received on this thread."""
    profiles = dict((catalog or {}).get("profiles", {}))
    for tool in tools or ():
        if tool.get("type") != "function" or not (fields := _fields(tool)):
            continue
        name = tool["name"]
        key = json.dumps([name, fields], separators=(",", ":"))
        # A changed definition with the same field names cannot be identified by
        # its fields. Never ask the model to choose between those two versions.
        if profiles.setdefault(key, fingerprints[name]) != fingerprints[name]:
            profiles[key] = None
    return profiles


REVISION_INSTRUCTION = (
    "Each tools.revise entry replaces an active function. Copy only the named unchanged "
    "entries from its previous parameters (or all parameters for reuse='parameters'). "
    "Use the supplied definition for everything else. Omitted fields are unavailable."
)


def _revision(previous, current, expected):
    """Describe a replacement, never a recursive patch or a new source of permissions."""
    old = previous.get("parameters")
    new = current.get("parameters")
    if not isinstance(old, dict) or not isinstance(new, dict):
        return None
    full = _encode(current)
    if len(full) <= len(REVISION_INSTRUCTION):
        return None
    if sha256(_encode(previous).encode()).hexdigest() != expected:
        return None
    replacement = current.copy()
    if _encode(old) == _encode(new):
        replacement.pop("parameters")
        replacement["reuse"] = "parameters"
    else:
        # Repeat the root rules (including required) in full. A reused property
        # references the *new* definition of its type, if that type changed.
        params = new.copy()
        carry = {}
        for group in ("properties", "$defs"):
            before, after = old.get(group), new.get(group)
            if not isinstance(before, dict) or not isinstance(after, dict):
                continue
            same = [k for k in after if k in before and _encode(before[k]) == _encode(after[k])]
            if same:
                carry[group] = same
                params[group] = {k: v for k, v in after.items() if k not in same}
        if not carry:
            return None
        replacement.update(parameters=params, reuse=carry)
    if len(_encode(replacement)) + len(REVISION_INSTRUCTION) + 16 < len(full):
        return replacement
    return None


def delta(catalog, previous, tools):
    """Fall back to full definitions on first use or without a confirmed active predecessor."""
    current = fingerprints(tools)
    known = catalog["definitions"]
    available = set(catalog["available"])
    restore = sorted(
        name for name in current.keys() - available if known.get(name) == current[name]
    )
    menus = catalog.get("profiles", {})
    upsert = []
    revise = []
    for tool in tools or ():
        if tool.get("type") != "function":
            continue
        name = tool["name"]
        if known.get(name) == current[name]:
            continue
        fields = _fields(tool)
        key = json.dumps([name, fields], separators=(",", ":"))
        if fields and menus.get(key) == current[name]:
            restore.append({"name": name, "fields": fields})
        elif name in available and name in previous and (
            update := _revision(previous[name], tool, known.get(name))
        ):
            revise.append(update)
        else:
            upsert.append(tool)
    remove = sorted(available - current.keys())
    if not (upsert or restore or remove or revise):
        return None
    changes = {"upsert": upsert, "remove": remove}
    if restore:
        changes["restore"] = restore
    if revise:
        changes["revise"] = revise
    return changes
