"""Versioned native-object associations; classification candidates never supply values."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict

from grammosaic.data.samples.preparation_types import CorrespondenceObject, ObjectCorrespondence

GLOTTOLOG_ALIGNMENT_RULE = "glottolog-primary-code-alignment-v1"


def _codes(value) -> list[str]:
    values = value.split() if isinstance(value, str) else value or []
    return sorted({item for item in values if isinstance(item, str) and item})


class GlottologAlignment:
    """Primary published code plus fixed Glottolog; native classification is evidence only."""

    rule = GLOTTOLOG_ALIGNMENT_RULE

    def __init__(self, languoids: dict):
        self.languoids = languoids
        self.contained = defaultdict(set)
        for code, node in languoids.items():
            if node.get("sections", {}).get("core", {}).get("level") == "language":
                for ancestor in node.get("ancestors", []):
                    self.contained[ancestor].add(code)

    def object(self, database: str, table: str, record: dict, code: str) -> CorrespondenceObject:
        node = self.languoids.get(code, {})
        ancestors = node.get("ancestors", [])
        auxiliary_level = node.get("sections", {}).get("core", {}).get("level")
        level = auxiliary_level
        auxiliary_codes = set()
        if auxiliary_level == "language":
            auxiliary_codes.add(code)
        elif auxiliary_level == "dialect":
            auxiliary_codes.update(
                ancestor
                for ancestor in ancestors
                if self.languoids.get(ancestor, {}).get("sections", {}).get("core", {}).get("level")
                == "language"
            )
        elif auxiliary_level == "family":
            auxiliary_codes.update(self.contained[code])
        issues = []
        scope = auxiliary_codes.copy()
        if level == "language":
            scope.add(code)
            if scope != {code}:
                issues.append("language_scope_disagrees_with_original_code")
        elif level == "dialect" and len(scope) != 1:
            issues.append("dialect_language_parent_unavailable_or_nonunique")
        if level not in {"language", "dialect", "family"}:
            level = None
            issues.append("level_unavailable")
        working = CorrespondenceObject(
            database=database,
            table=table,
            object_id=str(record["ID"]),
            glottocode=code,
            level=level,
            language_level_codes=sorted(scope),
            classification_consistent=not issues,
            classification_issues=issues,
            classification={
                "source": {
                    key: record[key]
                    for key in (
                        "level",
                        "Language_level_ID",
                        "lineage",
                        "Language_Level_Glottocodes",
                    )
                    if key in record
                },
                "glottolog": {
                    "level": auxiliary_level,
                    "ancestors": ancestors,
                    "language_level_codes": sorted(auxiliary_codes),
                },
            },
        )

        native = {
            field: record[field]
            for field in ("level", "Language_level_ID", "lineage", "Language_Level_Glottocodes")
            if field in record
        }
        differences = []
        if database == "grambank" and code in self.languoids:
            if native.get("level") and native["level"] != working.level:
                differences.append("source_auxiliary_level_conflict")
            if native.get("Language_level_ID") and set(_codes(native["Language_level_ID"])) != set(
                working.language_level_codes
            ):
                differences.append("source_auxiliary_language_scope_conflict")
        working.classification.update(
            source=native,
            source_differences=differences,
            working={
                "rule": self.rule,
                "state": "glottolog" if code in self.languoids else "primary_code_not_in_glottolog",
                "source_differences_affect_qualification": False,
            },
        )
        return working

    def relationships(
        self, languages: list[CorrespondenceObject], societies: list[CorrespondenceObject]
    ) -> list[ObjectCorrespondence]:
        at_code, at_scope, under_ancestor = defaultdict(dict), defaultdict(dict), defaultdict(dict)
        for language in languages:
            key = (language.database, language.table, language.object_id)
            at_code[language.glottocode][key] = language
            for code in language.language_level_codes:
                at_scope[code][key] = language
            for code in language.classification["glottolog"]["ancestors"]:
                under_ancestor[code][key] = language
        links = []
        for society in societies:
            candidates = dict(at_code[society.glottocode])
            for code in society.language_level_codes:
                candidates.update(at_scope[code])
            candidates.update(under_ancestor[society.glottocode])
            for code in society.classification["glottolog"]["ancestors"]:
                candidates.update(at_code[code])
            for language in candidates.values():
                links.append(self._relationship(language, society))
        return sorted(links, key=lambda link: (link.society.object_id, link.language.object_id))

    def _relationship(self, language, society) -> ObjectCorrespondence:
        common = set(language.language_level_codes) & set(society.language_level_codes)
        parent = next(iter(common)) if len(common) == 1 else None
        status = "candidate"
        if language.glottocode == society.glottocode:
            method, status = "exact_glottocode", "adopted"
            reason = "Same original published Glottocode; native objects remain distinct."
        elif not language.classification_consistent or not society.classification_consistent:
            conflicts = [*language.classification_issues, *society.classification_issues]
            method = (
                "classification_conflict"
                if any("conflict" in item or "disagrees" in item for item in conflicts)
                else "classification_unavailable"
            )
            reason = "Available classification does not establish one consistent language scope."
        elif "family" in {language.level, society.level}:
            method = "coarse_group"
            reason = "Contained language scope does not establish the society's actual languages."
        elif language.level == "language" and society.level == "dialect" and parent:
            method, status = "language_to_dialect", "adopted"
            reason = "Society's dialect belongs to the language-side language; scope association."
        elif language.level == "dialect" and society.level == "language" and parent:
            method = "dialect_to_language"
            reason = "Society's language assignment does not establish this specific dialect."
        else:
            language_ancestors = language.classification["glottolog"]["ancestors"]
            society_ancestors = society.classification["glottolog"]["ancestors"]
            nested = (
                language.glottocode in society_ancestors or society.glottocode in language_ancestors
            )
            method = "nested_dialect" if nested else "shared_language"
            reason = "Related dialect classifications do not establish the same observed variety."
        identity = {
            "rule": self.rule,
            "language": [language.database, language.table, language.object_id],
            "society": [society.database, society.table, society.object_id],
        }
        return ObjectCorrespondence(
            id=hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest(),
            language=language,
            society=society,
            method=method,
            status=status,
            parent_language_code=parent,
            reason=reason,
        )


def alignment_for_rule(rule, languoids=None):
    if rule == GLOTTOLOG_ALIGNMENT_RULE:
        return GlottologAlignment(languoids or {})
    raise ValueError("Unreviewed source eligibility rule")
