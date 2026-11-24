"""Versioned public reading facts and observation locators, separate from source stores."""

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from grammosaic.data.samples.analysis_scope import RULE as LANGUAGE_SCOPE_RULE
from grammosaic.data.samples.analysis_scope import validate_language_scope
from grammosaic.data.sources.frozen import (
    FrozenFiles,
    encoded,
    identity,
)

VERSION = "public-data-read-assets-v2"
PRIMARY = ("grambank", "wals", "dplace")
PUBLIC_SOURCES = (*PRIMARY, "glottolog", "edge", "autotyp")


class ReadAssets:
    """Verified public assets; calls return independent decoded values.

    verification_cache optionally reuses byte proofs from a trusted local runtime
    during the same host boot. audit forces byte verification; identity/version
    checks and live file-change revocation remain unconditional.
    """

    def __init__(
        self,
        directory,
        *,
        expected_id=None,
        source_cache_kib=16384,
        verification_cache=None,
        audit=False,
    ):
        from grammosaic.data.samples.alignment import (
            GLOTTOLOG_ALIGNMENT_RULE,
        )
        from grammosaic.data.samples.preparation_decisions import RULE
        from grammosaic.data.variables.value_semantics import RULE as SEMANTICS_RULE

        self.directory = Path(directory).resolve()
        if type(source_cache_kib) is not int or source_cache_kib <= 0:
            raise ValueError("Source page cache must be a positive integer in KiB")
        self._source_cache_kib = source_cache_kib
        path = self.directory / "manifest.json"
        raw = path.read_bytes()
        self.manifest = json.loads(raw)
        if (
            self.manifest.get("version") != VERSION
            or self.manifest.get("id")
            != identity({k: v for k, v in self.manifest.items() if k != "id"})
            or expected_id is not None
            and expected_id != self.manifest["id"]
        ):
            raise ValueError("Public read asset identity/version mismatch")
        if set(self.manifest["files"]) != {"reads.sqlite"}:
            raise ValueError("Invalid public read asset inventory")
        if self.manifest["rules"] != {
            "alignment": GLOTTOLOG_ALIGNMENT_RULE,
            "decisions": RULE,
            "semantics": SEMANTICS_RULE,
            "language_scope": LANGUAGE_SCOPE_RULE,
        }:
            raise ValueError("Public read asset scientific rule version changed")
        self.id = self.manifest["id"]
        self._matching_profiles = {}
        self._data_root = Path(self.manifest["data_root"])
        self._dependency_hashes = {
            Path(k).resolve(): v for k, v in self.manifest["dependencies"].items()
        }
        self.path = self.directory / "reads.sqlite"
        self._guard = FrozenFiles(
            {
                self.path: self.manifest["files"]["reads.sqlite"],
                path: hashlib.sha256(raw).hexdigest(),
                **{Path(k): v for k, v in self.manifest["dependencies"].items()},
            },
            verification_cache=verification_cache,
            audit=audit,
        )
        self._metadata = {}
        self._source_paths = {
            name: str((self._data_root / "databases/prepared" / name / "records.sqlite").resolve())
            for name in PRIMARY
        }
        self.check()

    def check(self):
        self._guard.check()

    def bind_root(self, data_root):
        self.check()
        if Path(data_root).resolve() != self._data_root:
            raise ValueError("Public read assets belong to a different source root")

    @contextmanager
    def connect(self):
        self.check()
        db = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)
        try:
            yield db
            self.check()
        finally:
            db.close()

    def metadata(self, key):
        self.check()
        if key not in self._metadata:
            with self.connect() as db:
                row = db.execute("SELECT payload FROM metadata WHERE key=?", (key,)).fetchone()
                if row is None:
                    raise KeyError(key)
                self._metadata[key] = row[0]
        result = json.loads(self._metadata[key])
        self.check()
        return result

    def dependency_digest(self, path):
        """Reuse a dependency already byte-verified by this live immutable handle."""
        self.check()
        return self._dependency_hashes[Path(path).resolve()]

    def variables(self, identifiers):
        from grammosaic.data.variables.structured import VariableCard

        with self.connect() as db:
            cards = dict(
                db.execute(
                    "SELECT id,payload FROM variables WHERE id IN (SELECT value FROM json_each(?))",
                    (encoded(identifiers),),
                )
            )
        return [VariableCard.model_validate_json(cards[identifier]) for identifier in identifiers]

    def records(self, source, table, identifiers, original):
        for ordinal, sid, payload in self.raw_records(source, table, identifiers, original):
            yield ordinal, sid, json.loads(payload)

    def raw_records(self, source, table, identifiers, original):
        # Attached read-only locator, using the retained source's ordinal primary key.
        self.check()
        retained = next(
            row[2] for row in original.execute("PRAGMA database_list") if row[1] == "main"
        )
        if retained != self._source_paths[source]:
            raise ValueError("Observation locator belongs to a different source database")
        if table not in self.metadata("schemas:" + source):
            raise KeyError(table)
        # Connection-local memory only: WALS observations are spread across source pages.
        # Keep their working set rather than repeatedly evicting it from SQLite's small cache.
        original.execute(f"PRAGMA main.cache_size=-{self._source_cache_kib}")
        original.execute("ATTACH DATABASE ? AS read_assets", (self.path.as_uri() + "?mode=ro",))
        join = "r.rowid=l.source_rowid AND "
        try:
            yield from original.execute(
                "SELECT r.ordinal,r.source_id,r.payload "
                "FROM read_assets.locators l JOIN records r "
                "ON " + join + "r.table_name=l.table_name AND r.ordinal=l.ordinal "
                "WHERE l.source=? AND l.table_name=? "
                "AND l.variable_id IN (SELECT value FROM json_each(?)) ORDER BY r.ordinal",
                (source, table, encoded(identifiers)),
            )
            self.check()
        finally:
            original.execute("DETACH DATABASE read_assets")

    def matching_profile(self, source, collection_id, *, audit=False):
        """Independent frozen copies from a verified asset; method replay is explicit."""
        from grammosaic.data.samples.matching import validate_matching
        from grammosaic.data.samples.matching_types import LanguageMatching, MatchingPopulation

        self.check()
        cache_key = source, collection_id
        if cache_key not in self._matching_profiles:
            with self.connect() as db:
                row = db.execute(
                    "SELECT population,matching FROM matching_profiles "
                    "WHERE source=? AND collection_id=?",
                    cache_key,
                ).fetchone()
            if row is None:
                raise ValueError("Unknown or inactive matching profile")
            population = MatchingPopulation.model_validate_json(row[0])
            matching = LanguageMatching.model_validate_json(row[1])
            if (
                population.version != "language-matching-population-v2"
                or matching.version != "society-language-matching-v3"
                or population.language_source != source
                or population.society_collection_id != collection_id
                or matching.population_id != population.id
                or matching.tie_break_seed != 0
            ):
                raise ValueError("Frozen matching profile bindings differ")
            validate_language_scope(source, population.languages)
            self._matching_profiles[cache_key] = population, matching
        if audit:
            validate_matching(*self._matching_profiles[cache_key])
        return tuple(model.model_copy(deep=True) for model in self._matching_profiles[cache_key])
