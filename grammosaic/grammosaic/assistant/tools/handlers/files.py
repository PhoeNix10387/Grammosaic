"""Read saved uploads as source content, never as agent instructions."""

from typing import Literal

from pydantic import Field, model_validator

from grammosaic.assistant.project_readings import project_location, project_reading
from grammosaic.data.sources.table_schemas import locate_tables
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.code_inputs import upload_location, upload_mount


class ResearchFilesRead(Model):
    file_id: str | None = Field(default=None, min_length=1)
    archive_id: str | None = Field(default=None, min_length=1)
    project_id: str | None = Field(default=None, min_length=1)
    revision: str | None = Field(default=None, min_length=1)
    directory: str | None = Field(default=None, min_length=1)
    path: str | None = Field(default=None, min_length=1)
    offset: int = Field(default=0, ge=0)
    limit: int | None = Field(default=None, ge=1, le=20_000)
    page: int = Field(default=1, ge=1)
    sheet: str | None = Field(default=None, min_length=1)
    lookup_column: str | None = Field(default=None, min_length=1)
    lookup_values: list[str] | None = Field(default=None, min_length=1, max_length=200)
    view: Literal["preview", "status", "contents", "search", "passage"] = "preview"
    query: str | None = Field(default=None, min_length=1, max_length=500)
    passage_id: str | None = Field(default=None, min_length=1, max_length=80)

    @model_validator(mode="after")
    def validate_view(self):
        if self.limit is None:
            self.limit = 4000 if self.path else 30
        if not self.path and self.limit > 200:
            raise ValueError("Limit lists and previews to 200 entries per read.")
        if self.directory and not self.path:
            raise ValueError("Use directory with one exact filename in path.")
        if self.project_id or self.revision or self.path:
            if not (self.project_id and self.revision):
                raise ValueError("Use a listed project_id and revision together.")
            if self.file_id or self.archive_id or self.sheet or self.page != 1:
                raise ValueError("Read a project separately from a material, sheet or PDF page.")
        if self.archive_id and self.file_id:
            raise ValueError("Select an archive_id to list members or a file_id to read one.")
        if self.lookup_column is not None or self.lookup_values is not None:
            if not (self.file_id and self.lookup_column and self.lookup_values):
                raise ValueError(
                    "For an exact lookup supply file_id, lookup_column and lookup_values."
                )
            if self.view != "preview" or self.sheet is not None or self.page != 1:
                raise ValueError(
                    "Use a CSV/TSV preview for exact lookup, without a sheet or PDF page."
                )
        if self.view != "preview" and not self.file_id:
            raise ValueError("Select an exact file_id for a prepared PDF view.")
        if (self.view == "search") != (self.query is not None):
            raise ValueError("Supply query only for the search view.")
        if (self.view == "passage") != (self.passage_id is not None):
            raise ValueError("Supply passage_id only for the passage view.")
        return self


def upload_reading(value, *, documents=()):
    """Persist reusable addresses on the reading that issued them, before projection."""
    if "files" in value:
        return {**value, "files": [
            item if item.get("media_type") in {"application/pdf", "image/png", "image/jpeg"}
            and (item["id"], item["sha256"]) not in documents
            else {**item, "complete_file": upload_mount(item)}
            for item in value["files"]
        ]}
    if not (item := value.get("file")):
        return value
    data_text = item.get("purpose") == "data" and value.get("format") == "text"
    if "rows" not in value and not data_text:
        return value
    bound = {**value, "complete_file": upload_mount(item)}
    if item.get("sha256") and value.get("format") in {"csv", "tsv"}:
        bound["original"] = upload_location(item)
    return bound


def research_files(host, ctx, args):
    from grammosaic.research.files import download_link, list_files, list_sources, read_content

    if args.project_id:
        return {"value": project_reading(host.service, ctx.owner, ctx.research_id, args)}
    if args.file_id is None:
        items, projects = list_sources(host.service, ctx.owner, ctx.research_id)
        if args.archive_id:
            items = [f for f in items if (f.get("archive") or {}).get("id") == args.archive_id]
            original = next((
                p for p in projects if p.get("archive_id") == args.archive_id and p.get("sha256")
            ), None)
            projects = []  # An original archive must not redirect to a newer project revision.
        end = args.offset + args.limit
        value = {"files": items[args.offset : end]}
        if projects:
            value["projects"] = [project_location(project) for project in projects[args.offset:end]]
            value["project_count"] = len(projects)
        if args.archive_id:
            if original:
                value["download_url"] = download_link(ctx.research_id, original["id"])
            elif items and (source := items[0].get("public_source")):
                value["download_url"] = download_link(ctx.research_id, source["archive_file_id"])
            elif items:
                value["original_archive_available"] = False
        for item in value["files"]:
            if not item.get("declared_tables"):
                continue
            try:
                declarations = read_content(
                    host.service, ctx.owner, ctx.research_id, item["id"], limit=1
                )["table_declarations"]
            except (ConflictError, InvalidInputError, NotFoundError) as exc:
                # A broken metadata file does not make the other uploads unreadable.
                value.setdefault("unavailable_manifests", []).append(
                    {"file_id": item["id"], "error": exc.code}
                )
                continue
            value.setdefault("table_schemas", []).append(locate_tables(item, declarations, items))
        longest = max(len(items), len(projects))
        if args.offset or end < longest:
            value.update(
                total=len(items), offset=args.offset, next_offset=end if end < longest else None
            )
        documents = set()
        if any(f.get("media_type") in {"application/pdf", "image/png", "image/jpeg"}
               for f in value["files"]):
            from grammosaic.research.page_images import grants

            documents = {
                (g.source.id, g.version) for g in grants(host.service, ctx.owner, ctx.research_id)
                if g.source.kind == "upload" and g.scope == "document"
            }
        return {"value": upload_reading(value, documents=documents)}
    if args.view != "preview":
        from grammosaic.research.files import prepared_file

        value = prepared_file(
            host.service,
            ctx.owner,
            ctx.research_id,
            args.file_id,
            args.view,
            query=args.query,
            passage_id=args.passage_id,
            offset=args.offset,
            limit=args.limit,
        )
        result = {**value, "view": args.view}
        missing = result.pop("missing_pages", None)
        if missing is not None:
            result["missing_page_count"] = len(missing)
        if args.view == "contents" and "pages" in result:
            end = args.offset + args.limit
            result.update(
                pages=result["pages"][args.offset : end],
                bookmarks=result["bookmarks"][args.offset : end],
                offset=args.offset,
                next_offset=(
                    end if end < max(len(value["pages"]), len(value["bookmarks"])) else None
                ),
            )
        return {"value": result}
    lookup = {}
    if args.lookup_column is not None:
        # The file ID is immutable within its study. Pin to the sent version when known,
        # without asking the model to reproduce a checksum or guess a record position.
        files = ctx.research.get("files") or []
        lookup = {
            "lookup_column": args.lookup_column,
            "lookup_values": args.lookup_values,
            "expected_sha256": next(
                (f["sha256"] for f in files if f["id"] == args.file_id), None
            ),
        }
    value = read_content(
        host.service,
        ctx.owner,
        ctx.research_id,
        args.file_id,
        offset=args.offset,
        limit=args.limit,
        page=args.page,
        sheet=args.sheet,
        **lookup,
    )
    if declarations := value.pop("table_declarations", None):
        items = list_files(host.service, ctx.owner, ctx.research_id)
        value["table_schemas"] = [locate_tables(value["file"], declarations, items)]
    return {"value": upload_reading(value)}
