"""Resolve cited works in one local bibliography, without implying that a passage was read."""

from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from research_literature.reading.validation import file_signature


@lru_cache(maxsize=4)
def _index(signature):
    from pycldf.sources import Sources

    # Never look up a URL or try an alternate file when a snapshot is unavailable.

    file = Path(signature[0])
    content = file.read_bytes()
    if file_signature(file) != signature:
        raise ValueError("Bibliography changed while reading")
    library = Sources()
    library.add(content.decode("utf-8-sig"))
    fields = {
        "title": "title",
        "author": "author",
        "editor": "editor",
        "year": "publication_year",
        "edition": "edition",
        "isbn": "isbn",
        "publisher": "publisher",
        "volume": "volume",
        "number": "issue",
        "pages": "pages",
        "booktitle": "booktitle",
        "journal": "journal",
        "doi": "doi",
        "glottolog_ref_id": "glottolog_ref_id",
    }
    return sha256(content).hexdigest(), {
        entry.id: {out: entry[k] for k, out in fields.items() if entry.get(k)} for entry in library
    }


def cited_works(bibliography, keys):
    """Keys are exact and local to this edition. A missing key never triggers a fuzzy match."""
    if not keys:
        return {}
    if bibliography is None:
        return {key: {"status": "bibliography_unavailable"} for key in keys}
    digest, records = _index(file_signature(bibliography))
    return {
        key: {
            "status": "bibliographic_record" if key in records else "key_not_found",
            "bibliography_sha256": digest,
            **records.get(key, {}),
        }
        for key in keys
    }
