"""Source-local variable identities, independent of any example research or sample."""

import hashlib
import json
import re
from functools import cached_property

from grammosaic.data.sources.database import SourceDatabase
from grammosaic.data.sources.frozen import signature
from grammosaic.errors import ConflictError, NotFoundError


_ID_TOKEN = re.compile(r"[A-Z0-9]+", re.IGNORECASE)
# The ASCII letter ranges under Python's IGNORECASE include these four characters.
_ID_CASE = str.maketrans("İıſK", "iisk")


def card_sha256(card):
    raw = (json.dumps(card, ensure_ascii=False, sort_keys=True) + "\n").encode()
    return hashlib.sha256(raw).hexdigest()


class VariableCatalog:
    def __init__(self, prepared_root):
        self.cards = {}
        self._payloads = {}
        self._dependencies = {}
        for directory in sorted(prepared_root.iterdir()):
            source = directory / "records.sqlite"
            if not source.is_file():
                continue
            self._dependencies[source.resolve()] = signature(source)
            for card in SourceDatabase(directory).cards():
                parameter = card.get("parameter", {})
                reference = {
                    "id": card["id"],
                    "database": card["database"],
                    "name": parameter.get("Name") or card["id"],
                    "description": parameter.get("Description") or "",
                    "path": "",
                    "sha256": card_sha256(card),
                }
                self.cards[card["id"]] = reference
                self._payloads[card["id"]] = card
        self.fingerprint = "source-variable-catalog-v1"
        self.manifest = {
            "schema": "source-variable-catalog-v1",
            "evidence_fingerprint": self.fingerprint,
            "lexical_sha256": "",
            "cards": list(self.cards.values()),
            "files": {},
        }
        self.manifest_bytes = json.dumps(self.manifest, sort_keys=True).encode()

    @cached_property
    def _mention_index(self):
        from grammosaic.data.sources.foundation import VARIABLE_DATABASES

        by_token = {}
        for identity in self.cards:
            source, _, code = identity.partition(":")
            if source not in VARIABLE_DATABASES or not code:
                continue
            token = _ID_TOKEN.search(code)
            key = token.group().translate(_ID_CASE).lower() if token else ""
            by_token.setdefault(key, []).append((code, identity))
        return by_token

    def mentioned_ids(self, text):
        """Resolve literal catalogue codes in a message, preserving punctuation and boundaries."""
        tokens = {token.translate(_ID_CASE).lower() for token in _ID_TOKEN.findall(text)}
        candidates = (item for key in tokens | {""} for item in self._mention_index.get(key, ()))
        return {
            identity for code, identity in candidates
            if re.search(r"(?<![A-Za-z0-9])" + re.escape(code) + r"(?![A-Za-z0-9])",
                         text, re.IGNORECASE)
        }

    def check(self):
        if any(
            not path.is_file() or signature(path) != stamp
            for path, stamp in self._dependencies.items()
        ):
            raise ConflictError("Source variable catalog changed; restart with verified sources")

    def card(self, identity):
        self.check()
        if identity not in self._payloads:
            raise NotFoundError
        return self._payloads[identity]

    def measurements(self, values):
        self.check()
        identities = set()
        for value in values:
            ref = self.cards.get(value["id"])
            if ref is None or ref["sha256"] != value["sha256"] or value["id"] in identities:
                raise ConflictError("Measurement identity changed or repeated")
            identities.add(value["id"])


class FoundationCatalog(VariableCatalog):
    """Search descriptors from declared source variables, without research eligibility."""

    def __init__(self, root):
        from grammosaic.data.sources.foundation import (
            VARIABLE_DATABASES,
            FoundationData,
            source_version,
        )

        self.data = FoundationData(root)
        self.foundation = self.data
        self.cards = {}
        self._payloads = {}
        self._dependencies = {}
        for database in VARIABLE_DATABASES:
            with self.data.open_discovery(database) as discovery:
                reader = discovery.source
                supplement = discovery.discovery_path.resolve()
                self._dependencies[supplement] = signature(supplement)
                path = reader.path.resolve()
                stamp = signature(path)
                self._dependencies[path] = stamp
                codes = {}
                for code in reader.table("codes"):
                    codes.setdefault(code["variable_id"], []).append(code)
                datasets = (
                    {row["contribution_id"]: row for row in reader.table("datasets")}
                    if database == "dplace"
                    else {}
                )
                chapters = (
                    {row["chapter_id"]: row for row in reader.table("chapters")}
                    if database == "wals"
                    else {}
                )
                topics = (
                    {row["topic_id"]: row for row in reader.table("topics")}
                    if database == "wals"
                    else {}
                )
                for variable in reader.table("variables"):
                    native = variable["variable_id"]
                    identity = f"{database}:{native}"
                    descriptor = {
                        **variable,
                        "id": identity,
                        "database": database,
                        "variable_id": native,
                        "name": variable.get("name") or native,
                        "description": variable.get("description") or "",
                        "object_kind": "society" if database == "dplace" else "language",
                        "codes": codes.get(native, []),
                        "source_version": source_version(reader),
                        "dataset": datasets.get(variable.get("dataset_id")),
                    }
                    if database == "wals":
                        chapter = chapters.get(variable.get("chapter_id"))
                        descriptor["chapter"] = chapter
                        descriptor["topic"] = (
                            topics.get(chapter.get("topic_id")) if chapter else None
                        )
                    self._payloads[identity] = descriptor
                    self.cards[identity] = {
                        "id": identity,
                        "database": database,
                        "name": descriptor["name"],
                        "description": descriptor["description"],
                        "path": "",
                        "sha256": card_sha256(descriptor),
                    }
                if signature(path) != stamp:
                    raise ConflictError("Source variable catalog changed during reading")
        from research_data.discovery import fingerprint

        self.fingerprint = card_sha256(
            {
                "cards": list(self.cards.values()),
                "sources": {
                    str(path.relative_to(self.data.root)): fingerprint(path)
                    for path in self._dependencies
                },
            }
        )
        self.check()
        self.manifest = {
            "schema": "foundation-variable-catalog-v1",
            "evidence_fingerprint": self.fingerprint,
            "lexical_sha256": "",
            "cards": list(self.cards.values()),
            "files": {},
        }
        self.manifest_bytes = json.dumps(self.manifest, sort_keys=True).encode()

    def card(self, identity):
        from copy import deepcopy

        return deepcopy(super().card(identity))

    def discovery_records(self, kind):
        """Complete discovery records; shared sections occur once per source.

        research-data measurement IDs remain opaque; app IDs and descriptor hashes
        are supplied on measurement records for candidate delivery.
        """
        from grammosaic.data.sources.foundation import VARIABLE_DATABASES

        self.check()
        for database in VARIABLE_DATABASES:
            with self.data.open_discovery(database) as reader:
                if kind == "measurements":
                    for item in reader.measurements():
                        record = reader.measurement(item["variable_id"])
                        app_id = f"{database}:{item['variable_id']}"
                        if database == "wals":
                            record["chapter"] = self._payloads[app_id].get("chapter")
                            record["topic"] = self._payloads[app_id].get("topic")
                        yield {
                            **record,
                            "id": app_id,
                            "database": database,
                            "sha256": self.cards[app_id]["sha256"],
                        }
                else:
                    yield from reader.records(kind)
        self.check()
