"""On-demand source definitions and exact discovery document reads."""

from grammosaic.errors import NotFoundError


def source_details(catalog, identifier, *, document_id=None, section_id=None, include_codes=False):
    catalog.check()
    if identifier not in catalog.cards:
        raise NotFoundError
    foundation = getattr(catalog, "foundation", None)
    if foundation is None:
        raise NotFoundError("Structured source documentation is unavailable")
    result = foundation.source_details(
        identifier, document_id=document_id, section_id=section_id, include_codes=include_codes
    )
    catalog.check()
    return result
