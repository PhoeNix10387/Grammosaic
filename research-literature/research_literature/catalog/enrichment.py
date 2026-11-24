"""Physical-identity-aware matching for explicit, fill-only bibliographic maintenance."""

from __future__ import annotations

import json
import re
import unicodedata

from research_literature.catalog.bibliography import FIELDS
from research_literature.catalog.metadata_sources import doi, tokens

IDENTITY_FIELDS = ("title", "authors", "editors", "year", "doi", "isbn", "resource_type")
BOOKS = {"book", "monograph", "edited-book", "reference-book"}
SPECIAL = {
    "supplement",
    "manuscript",
    "preprint",
    "working-paper",
    "position-paper",
    "talk",
    "newsletter",
    "journal-issue",
    "manual",
    "proceedings",
    "report",
    "dissertation",
}


def normalized_title(value):
    return "".join(tokens(value))


def isbn_set(value):
    return {
        re.sub(r"[^0-9X]", "", str(v).upper())
        for v in (value if isinstance(value, list) else [value])
        if v
    }


def person(value):
    parts = str(value).split(",", 1)
    ordered = " ".join(reversed(parts)) if len(parts) == 2 else str(value)
    return tokens(
        "".join(c for c in unicodedata.normalize("NFKD", ordered) if not unicodedata.combining(c))
    )


def contributors_match(current, candidate):
    # An editor is not an author. Confirm every known contributor, not one surname overlap.
    role = "authors" if current.get("authors") else "editors"
    known = [person(n) for n in current.get(role, []) if person(n)]
    incoming = [person(n) for n in candidate.get(role, []) if person(n)]
    if not known or len(incoming) < len(known):
        return False
    remaining = list(incoming)
    for a in known:
        found = next(
            (
                b
                for b in remaining
                if a[-1] == b[-1]
                and (a[0] == b[0] or (min(len(a[0]), len(b[0])) == 1 and a[0][0] == b[0][0]))
            ),
            None,
        )
        if found is None:
            return False
        remaining.remove(found)
    return True


def rejected_sources(db, work_id, current):
    """Derive per-work exclusions from active reversible correction history."""
    rejected_dois, rejected_urls = set(), set()
    for field, before, after in db.execute(
        "SELECT c.field,c.before_json,c.after_json FROM metadata_changes c "
        "JOIN metadata_batches b USING(batch_id) WHERE c.work_id=? AND b.status='applied' "
        "AND c.field IN ('doi','bibliographic_url')",
        (work_id,),
    ):
        old, new = json.loads(before).get("value"), json.loads(after).get("value")
        if not old or old == new:
            continue
        old_doi = doi(old)
        if old_doi and old_doi != doi(new) and old_doi != doi(current.get("doi")):
            rejected_dois.add(old_doi)
        if (
            field == "bibliographic_url"
            and old != current.get(field)
            and (not old_doi or old_doi != doi(current.get("doi")))
        ):
            rejected_urls.add(old.rstrip("/").lower())
    return {"dois": sorted(rejected_dois), "urls": sorted(rejected_urls)}


def assess_candidate(current, candidate, rejected):
    """A narrow automatic lane; version ambiguity remains a review candidate."""
    reasons = []
    identifier = doi(candidate.get("doi"))
    exact_doi = bool(identifier and identifier == doi(current.get("doi")))
    if (
        identifier in rejected["dois"]
        or str(candidate.get("bibliographic_url", "")).rstrip("/").lower() in rejected["urls"]
    ):
        reasons.append("previously_rejected_source")
    title = normalized_title(current.get("title"))
    if not title or title != normalized_title(candidate.get("title")):
        reasons.append("title_not_exact")
    if len(tokens(current.get("title"))) < 4 and not exact_doi:
        reasons.append("generic_title_needs_identifier")
    if not contributors_match(current, candidate):
        reasons.append("contributors_not_confirmed")
    if current.get("doi") and identifier != doi(current["doi"]):
        reasons.append("different_registered_doi")
    if current.get("year") and candidate.get("year") != current["year"]:
        reasons.append("publication_year_not_confirmed")
    kind, incoming = current.get("resource_type"), candidate.get("resource_type")
    review = re.search(r"\breview\b|\bPp\.|\bHb\b|\bPb\b", current.get("title", ""), re.I)
    if review or kind in SPECIAL:
        reasons.append("document_role_or_version_requires_review")
    elif kind in BOOKS:
        if incoming not in BOOKS or not (
            isbn_set(current.get("isbn")) & isbn_set(candidate.get("isbn"))
        ):
            reasons.append("book_edition_not_confirmed")
    elif kind in {"journal-article", "book-chapter", "proceedings-article"}:
        if incoming != kind:
            reasons.append("resource_type_conflict")
    elif not exact_doi:
        reasons.append("document_version_not_confirmed")
    if (
        isbn_set(current.get("isbn"))
        and isbn_set(candidate.get("isbn"))
        and not (isbn_set(current["isbn"]) & isbn_set(candidate["isbn"]))
    ):
        reasons.append("isbn_conflict")
    return {"accepted": not reasons, "reasons": reasons, "exact_doi": exact_doi}


def fill_missing(current, candidate):
    """Never overwrite physical identity or any populated field, even cosmetically."""
    fields = {
        k: v
        for k, v in candidate.items()
        if k in FIELDS and k != "title" and not current.get(k) and v not in (None, "", [])
    }
    if current.get("editors") and not current.get("authors"):
        fields.pop("authors", None)
    if current.get("authors") and not current.get("editors"):
        fields.pop("editors", None)
    abstract = fields.get("source_abstract")
    if abstract:
        licenses = json.dumps(abstract.get("licenses", []))
        if not re.search(r"https?://creativecommons\.org/(?:licenses|publicdomain)/", licenses):
            fields.pop("source_abstract")
    return fields
