"""One-turn image handoff. Journal coordinates and grants, never rendered pages."""

from dataclasses import dataclass, field

from grammosaic.errors import AssetUnavailableError, GrammosaicError, InvalidAuthorizationError
from grammosaic.platform.model_requests import (
    MAX_MODEL_IMAGE_BYTES,
    IncompleteImages,
    ModelImage,
    ModelResponseError,
)
from grammosaic.research import page_images, page_rendering


def _upload_grants(dependencies):
    return {
        page_images.PageSource(kind="upload", id=dep["file_id"]).key: dep["revision"]
        for dep in dependencies
    }


def _combine(*groups):
    """A new grant can't erase a withdrawal affecting earlier evidence."""
    grants = {}
    for group in groups:
        for key, revision in group.items():
            grants[key] = min(grants.get(key, revision), revision)
    return grants


@dataclass
class PageDelivery:
    service: object
    ctx: object
    web_allowed: object
    pending: dict = field(default_factory=dict)
    documents: dict = field(default_factory=dict)
    attached: dict = field(default_factory=dict)
    missing: dict = field(default_factory=dict)
    encode: object = str

    def include_documents(self, dependencies):
        self.documents = _combine(self.documents, _upload_grants(dependencies))

    def locations(self, *, allow_web):
        """A short directory of explicit choices. Full coordinates remain on demand."""
        access = page_images.grants(self.service, self.ctx.owner, self.ctx.research_id)
        locations = []
        for grant in access:
            if grant.source.kind == "web" and not allow_web:
                continue
            item = {"title": grant.title, "source": grant.source.model_dump(exclude_none=True)}
            if grant.source.kind == "upload" and grant.title.lower().endswith(".pdf"):
                item["read_text"] = {
                    "tool": "research.files", "arguments": {"file_id": grant.source.id},
                    "page": "Use the same physical page for prose; search for other wording.",
                }
            if grant.scope == "document":
                item["pages"] = "as needed"
            else:
                pages = sorted({part.page for part in grant.regions})
                item["authorized_regions_on_pages"] = pages[:12]
                if len(pages) > 12:
                    item["more_pages"] = len(pages) - 12
            locations.append(item)
        if not locations:
            return None
        return {"reader": "evidence.page", "locations": locations[:6], "total": len(locations)}

    def request(self, result):
        value = result.data["value"]
        if value.get("delivery") == "requested":
            self.pending[result.result_ref] = value

    def _active(self):
        if self.ctx.cancelled.is_set():
            return False
        with self.service.database.session() as session:
            from sqlalchemy import select

            from grammosaic.storage.workspace import ResearchRecord, TaskRow

            return bool(session.scalar(
                select(TaskRow.id).join(ResearchRecord).where(
                    TaskRow.id == self.ctx.task_id,
                    TaskRow.research_id == self.ctx.research_id,
                    TaskRow.status == "running",
                    TaskRow.generation == self.ctx.task_generation,
                    ResearchRecord.owner_id == self.ctx.owner,
                )
            ))

    def _render(self, image, revision, cache):
        source = page_images.PageSource.model_validate(image["source"])
        ctx = self.ctx
        active = page_images.grants(self.service, ctx.owner, ctx.research_id, source=source)
        if not active:
            return None
        rule = active[0]
        if rule.revision != revision or rule.version != image["version"]:
            return None
        page = image["page"]
        region = image.get("region")
        if rule.scope != "document" and not (
            region and rule.covers(page_images.PageRegion(page=page, region=region))
        ):
            return None
        grants = {source.key: revision}
        if source.kind == "artifact":
            from grammosaic.research.code_images import dependencies

            # The figure and every original mounted by its script must remain
            # authorized both at dispatch and when reusing the resulting thread.
            parents = dependencies(self.service, ctx.owner, ctx.research_id, [source.id])
            grants.update(_upload_grants(parents))
        doc = cache.get(source.key)
        if doc is None:
            doc = page_rendering.resolve(
                self.service, ctx.owner, ctx.research_id, source,
                allowed=self.web_allowed if source.kind == "web" else None, cancelled=ctx.cancelled,
            )
            # Reuse a checked PDF across adjacent crops in this dispatch only.
            cache.clear()
            cache[source.key] = doc
        if doc.version != rule.version:
            return None
        return grants, doc.render(page, region)

    def _check_thread(self, used):
        if not page_images.current(
            self.service.database, self.ctx.research_id, _combine(used, self.documents)
        ):
            # The old CLI transcript can contain images even after compaction.
            # Re-enter via the existing missing-thread recovery without replaying any operations.
            raise ModelResponseError(
                "Previously supplied visual evidence is no longer authorized",
                code="conversation_not_found", metrics={"codex_not_sent": True},
            )

    def loader(self, used):
        if not self.pending and not used and not self.documents:
            return None

        def at_dispatch():
            self.attached.clear()
            self.missing.clear()
            self._check_thread(used)
            if not self.pending:
                return None
            if not self._active():
                return ()
            images = []
            cache = {}
            size = 0
            for ref, value in self.pending.items():
                page = value["page_image"]
                try:
                    rendered = self._render(page, value["revision"], cache)
                except InvalidAuthorizationError:
                    self.missing[ref] = "access is no longer permitted"
                    continue
                except AssetUnavailableError:
                    self.missing[ref] = "page temporarily unavailable. Retry if needed."
                    continue
                except (GrammosaicError, OSError):
                    self.missing[ref] = "original or requested region unreadable"
                    continue
                if not rendered:
                    self.missing[ref] = "permission or version changed; check current scope"
                    continue
                grants, png = rendered
                where = page.get("region") or "full page"
                label = f"{self.encode(ref)} physical page {page['page']} {where}"
                images.append(ModelImage(label, png))
                size += len(png)
                if size > MAX_MODEL_IMAGE_BYTES:
                    # The transport describes the aggregate limit without sending a partial batch.
                    self.attached.clear()
                    break
                self.attached[ref] = grants
            self._check_thread(used)
            supplied = _combine(*self.attached.values())
            if (
                not self._active()
                or not page_images.current(self.service.database, self.ctx.research_id, supplied)
                or (
                    self.web_allowed and not self.web_allowed()
                    and any(
                        v["page_image"]["source"]["kind"] == "web" for v in self.pending.values()
                    )
                )
            ):
                self.attached.clear()
                return ()
            if self.missing:
                omissions = {self.encode(k): v for k, v in self.missing.items()}
                return IncompleteImages(images, omissions)
            return images

        return at_dispatch

    def has_unconfirmed_access(self):
        """Prepared for this dispatch, but absent from the last confirmed cursor."""
        return bool(self.attached or self.documents)

    def delivered(self, metrics):
        scopes = self.documents
        if self.attached and metrics.get("codex_image_count") == len(self.attached):
            metrics["codex_image_refs"] = list(self.attached)
            scopes = _combine(scopes, *self.attached.values())
        if self.missing:
            metrics["codex_image_omissions"] = dict(self.missing)
        self.missing.clear()
        self.pending.clear()
        self.attached.clear()
        self.documents = {}
        return scopes
