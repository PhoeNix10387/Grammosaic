"""Locate a source image. The CLI receives pixels only on the next authorized turn."""

from pydantic import Field, model_validator

from grammosaic.assistant.tools.contracts import ObjectOutput
from grammosaic.assistant.tools.types import Tool
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research import page_images as pages


class ReadPage(Model):
    source: pages.PageSource | None = None
    page: pages.Number | None = Field(
        None, description="Physical PDF page starting at 1; 1 for an image."
    )
    region: list[pages.Coordinate] | None = Field(
        None, min_length=4, max_length=4,
        description="Visible left, top, right, bottom on the displayed page, each from 0 to 1."
    )
    version: pages.Digest | None = None

    @model_validator(mode="after")
    def location(self):
        if self.source is None and (self.page or self.region or self.version):
            raise ValueError("Use the identified page source.")
        if self.region:
            if not self.page:
                raise ValueError("Supply the page containing the region.")
            pages.PageRegion(page=self.page, region=self.region)
        return self


def register(host):
    host.tools["evidence.page"] = Tool(
        "evidence.page",
        "Use the text reader for prose. Inspect an authorized PDF or image for visual form, "
        "alignment or layout. With no page, list authorized locations. Use an issued source, "
        "physical page and optional crop. With a single authorized selection on that page, "
        "omitting region requests just the selection. Inspect the actual attached pixels before "
        "claiming a reading. Cite the returned passage. This never grants access.",
        ReadPage, ObjectOutput, lambda ctx, args: read(host, ctx, args),
        discovery_summary="See an authorized original page, table, example or image region.",
    )


def _info(host, ctx, source):
    """An unapproved request may identify an owned original, never return image bytes."""
    if source.kind == "web":
        from grammosaic.research.evidence_readings import read_saved_evidence

        receipt = read_saved_evidence(host.service, ctx.owner, ctx.research_id, source.id)
        value = (receipt.get("data") or {}).get("value") or {}
        if (receipt.get("tool") != "web.fetch" or receipt.get("status") != "ok"
                or value.get("format") != "pdf" or not value.get("sha256")
                or not value.get("page_count") or receipt.get("result_ref") != source.id):
            raise NotFoundError("未找到已读取的网页 PDF。")
        return value["sha256"], value.get("title") or "网页 PDF", value["page_count"]
    if source.kind == "artifact":
        from grammosaic.research.code_inputs import check_image_dependencies

        check_image_dependencies(host.service, ctx.owner, ctx.research_id, source.id)
    doc = pages._resolve(host.service, ctx.owner, ctx.research_id, source)
    return doc.version, doc.title, doc.total_pages


def read(host, ctx, args):
    available = pages.grants(host.service, ctx.owner, ctx.research_id, source=args.source)
    web_enabled = "web.fetch" in host.tools
    if not args.page:
        return {"value": {"authorized": [
            item.model_dump(mode="json", exclude_none=True) for item in available
            if item.source.kind != "web" or web_enabled
        ]}}
    source = args.source
    if source.kind == "web" and not web_enabled:
        raise InvalidInputError("当前未启用网页原文读取。")
    grant = next(iter(available), None)
    if grant:
        version, title, total = grant.version, grant.title, grant.total_pages
    else:
        version, title, total = _info(host, ctx, source)
    if args.version and args.version != version:
        raise ConflictError("图页的文件版本不同，请核对原件。")
    if args.page > total:
        raise InvalidInputError(f"原件共 {total} 页，请使用实际页码。")
    limits = [r for r in (grant.regions if grant else ()) if r.page == args.page]
    region = args.region
    if not region and len(limits) == 1:
        region = limits[0].region
    permitted = grant and (
        grant.scope == "document" or
        region and grant.covers(pages.PageRegion(page=args.page, region=region))
    )
    image = {
        "source": source.model_dump(exclude_none=True),
        "title": title, "version": version, "total_pages": total, "page": args.page,
        **({"region": list(region)} if region else {}),
    }
    if not permitted:
        options = [item.model_dump(mode="json") for item in limits]
        return {"value": {
            "page_image": dict(image, permission_required=True),
            "delivery": "not_authorized",
            "authorized_regions_on_page": options,
            "note": "Choose one authorized region." if len(options) > 1 and not region else
            "No pixels requested. Use available text, or let the researcher authorize this "
            "location if the visual distinction matters.",
        }}
    return {"value": {
        "page_image": image, "revision": grant.revision, "delivery": "requested",
    }}


def _action(source, page=None, version=None):
    return {
        "tool": "evidence.page",
        "arguments": {
            "source": source, **({"page": page} if type(page) is int and page > 0 else {}),
            **({"version": version} if version else {}),
        },
    }


def page_read(result):
    """Offer a host-issued locator only for a particular, addressable reading."""
    data = (result.get("data") or {}).get("value")
    if not isinstance(data, dict):
        return None
    tool = result.get("tool")
    if tool == "research.files":
        file = data.get("file") or {}
        if file.get("id") and file.get("media_type") in {
            "application/pdf",
            "image/jpeg",
            "image/png",
        }:
            loc = (data.get("reading") or {}).get("location") or {}
            return _action(
                {"kind": "upload", "id": file["id"]},
                data.get("page") or loc.get("page"), file.get("sha256"),
            )
    if tool == "web.fetch" and data.get("format") == "pdf" and data.get("page_count"):
        return _action({"kind": "web", "id": result["result_ref"]}, version=data.get("sha256"))
    if tool in ("literature.read", "literature.contents", "literature.quote"):
        source = data.get("source") or {}
        release = source.get("release") or (result.get("resource_versions") or {}).get("literature")
        if (release and source.get("document_id") and source.get("source_format", "pdf") == "pdf"
                and source.get("file_sha256")):
            return _action(
                {"kind": "library", "id": source["document_id"], "release": release},
                ((data.get("reading") or {}).get("location") or {}).get("page"),
                source["file_sha256"],
            )
    if tool == "code.artifact":
        inp = result.get("input", {})
        name = inp.get("name") or inp.get("artifact_name")
        if inp.get("run_id") and name and name.lower().endswith((".png", ".jpg", ".jpeg", ".pdf")):
            return _action({"kind": "artifact", "id": inp["run_id"], "artifact_name": name}, 1)
    return None
