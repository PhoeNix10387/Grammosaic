"""Explicit manifest; no directory scanning, implicit skill discovery or executable prose."""

import hashlib
import json
from importlib.resources import files

from research_methods.method_references import method_references

from grammosaic import assistant

ROOT = files("grammosaic.assistant.skills").joinpath("packages")


def package_hash(files):
    payload = files
    if "method_references.json" in files:
        by_part = json.loads(files["method_references.json"])
        keys = (key for part in by_part.values() for key in part)
        payload = {"files": files, "method_references": method_references(*keys)}
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


class SkillRegistry:
    def __init__(self, root=ROOT):
        self.root = root
        self.manifest = json.loads((root / "registry.json").read_text())
        if not assistant.MULTI_AGENT_ENABLED:
            for skill in self.manifest["skills"]:
                if skill["id"] == "research":
                    skill["parts"].pop("worker", None)
                    skill["part_summaries"].pop("worker", None)
        self.loaded = []
        self._packages = {}
        skills = [s["id"] for s in self.manifest["skills"]]
        if len(set(skills)) != len(skills):
            raise ValueError("Duplicate skill identity")
        for item in self.manifest["skills"]:
            if any("/" in n or "\\" in n or n in {".", ".."} for n in [item["id"], *item["files"]]):
                raise ValueError("Invalid skill resource name")
            parts = item.get("parts", {})
            if set(parts.values()) - set(item["files"]) or "entry" in parts:
                raise ValueError("Skill parts must name registered package files")
            summaries = item["part_summaries"]
            if set(summaries) != {"entry", *parts} or any(
                not isinstance(summary, str) or not summary.strip()
                for summary in summaries.values()
            ):
                raise ValueError("Every skill part must have a readable purpose")

    def catalogue(self):
        """Knowledge availability is independent of host tool permissions."""
        return [
            {
                **{key: skill[key] for key in ("id", "version", "summary", "sha256")},
                "parts": self.parts(skill["id"]),
                "part_summaries": dict(skill["part_summaries"]),
            }
            for skill in self.manifest["skills"]
        ]

    def parts(self, identity):
        item = next(s for s in self.manifest["skills"] if s["id"] == identity)
        return ["entry", *item.get("parts", {})]

    def load(self, identity, part="entry"):
        item = next((s for s in self.manifest["skills"] if s["id"] == identity), None)
        if item is None or part not in self.parts(identity):
            raise KeyError("Unknown skill or part")
        files = self._packages.get(identity)
        if files is None:
            files = {name: (self.root / identity / name).read_text() for name in item["files"]}
            if package_hash(files) != item["sha256"]:
                raise ValueError("Skill content changed")
            # Freeze the verified package for this execution. Entry and task stages share
            # these same bytes; a new registry reads and verifies the current package.
            self._packages[identity] = files
        content = files[{"entry": "SKILL.md", **item.get("parts", {})}[part]]
        by_part = json.loads(files.get("method_references.json", "{}"))
        receipt = {
            "id": identity,
            "version": item["version"],
            "sha256": item["sha256"],
            "part": part,
        }
        self.loaded.append(receipt)
        return {
            **receipt,
            "content": content,
            "method_references": method_references(*by_part.get(part, [])),
        }
