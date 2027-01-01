"""Research retrieval priorities shared by assistant tools and the workbench."""

from research_literature.catalog.bibliography import doi


def search_literature(search, arguments):
    """Let the shared reader apply relevance, curation and grouping in one scope."""
    return search(**{"prefer_p1": True, **arguments})


def catalogue_literature(library, **arguments):
    """Show priority works first while retaining the library's stable order within each tier."""
    items = library.catalogue(**arguments)
    return sorted(items, key=lambda item: (
        not item.get("matched_chapters"), item["classification"].get("priority") != "P1"
    ))


def _upload_candidates(service, ctx):
    """Only consult existing bibliographic receipts. No PDF extraction or lookup is started."""
    from grammosaic.research import upload_jobs
    from grammosaic.research.files import list_files
    from grammosaic.research.private_files import private_directory

    files = list_files(service, ctx.owner, ctx.research_id)
    root = private_directory(service.config.runtime_root, "uploads", ctx.research_id)
    for item in files:
        if item["purpose"] != "literature":
            continue
        pdf = upload_jobs.is_literature_pdf(item)
        directory = root / item["id"]
        metadata = {}
        if pdf and not directory.is_symlink() and not (directory / "metadata.json").is_symlink():
            metadata = upload_jobs.load(directory, "metadata")
        fields = metadata.get("fields") or {}
        yield {
            "origin": "upload", "filename": item["filename"], "sha256": item["sha256"],
            **{k: fields[k] for k in ("title", "year", "authors", "doi") if fields.get(k)},
            **({"metadata_status": metadata["status"]} if metadata else {}),
            "read": {"tool": "research.files", "arguments": {
                "file_id": item["id"], "view": "status" if pdf else "preview",
            }},
        }


def study_candidates(service, ctx, query, *, web_enabled, library_items=()):
    """Keep editions separate. Only a selected reader can supply source text."""
    from grammosaic.research.web_readings import web_candidates

    identifier = doi(query)
    title = " ".join(query.casefold().split())

    def match(item):
        if identifier:
            return "doi" if identifier == doi(item.get("doi")) else None
        for key in ("title", "filename"):
            if title in " ".join((item.get(key) or "").casefold().split()):
                return key
        return None

    documents = {}
    for item in library_items:
        if item.get("document_id") and item.get("file_sha256"):
            documents.setdefault(item["file_sha256"], []).append(item["document_id"])
    for upload in _upload_candidates(service, ctx):
        matched = match(upload)
        copies = documents.get(upload.get("sha256"))
        if matched or copies:
            yield {
                **upload,
                "matched_by": [matched] if matched else ["file_sha256"],
                **({"same_file_as": copies} if copies else {}),
            }
    for page in web_candidates(
        service, ctx.owner, ctx.research_id, task_id=ctx.task_id, current=ctx.results
    ):
        if not (matched := match(page)):
            continue
        if web_enabled and page["origin"] == "literature.web" and page["saved_scope"] in {
            "citation_only", "title_only", "search_snippet",
        }:
            read = {"tool": "web.fetch", "arguments": {"url": page["url"]}}
        else:
            read = {"tool": "evidence.result", "arguments": {"result_ref": page["result_ref"]}}
        yield {**page, "matched_by": [matched], "read": read}
