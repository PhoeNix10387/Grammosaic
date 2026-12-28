"""Research-scoped permission to send an identified page or rectangle.

Opening an original in the browser is local to the reader. Only a researcher
can write a grant. Assistant tools consume it, and store coordinates only.
"""

from contextlib import nullcontext
from hashlib import sha256
from typing import Annotated, Literal

from fastapi import Depends, Response
from pydantic import Field, StrictInt, StringConstraints, model_validator
from sqlalchemy import select, text

from grammosaic.app.storage import PagePermissionRow, ResearchRecord
from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.platform.contracts import Model
from grammosaic.research import page_rendering

Identifier = Annotated[str, StringConstraints(min_length=1)]
Digest = Annotated[str, StringConstraints(pattern="^[0-9a-f]{64}$")]
Number = Annotated[StrictInt, Field(ge=1)]
Coordinate = Annotated[float, Field(strict=True, ge=0, le=1)]
Bounds = tuple[Coordinate, Coordinate, Coordinate, Coordinate]


class PageSource(Model):
    kind: Literal["upload", "library", "web", "artifact"]
    id: Identifier = Field(
        description="File ID, library document ID, web.fetch result ref or run ID."
    )
    release: Identifier | None = None
    artifact_name: Identifier | None = None

    @model_validator(mode="after")
    def located(self):
        if self.kind == "web" and "#" in self.id:
            raise ValueError("Select the full web.fetch result reference.")
        if (self.kind == "library") != (self.release is not None):
            raise ValueError("A library document needs its reading release.")
        if (self.kind == "artifact") != (self.artifact_name is not None):
            raise ValueError("A code output needs its artifact name.")
        return self

    @property
    def key(self):
        return sha256(self.model_dump_json(exclude_none=True).encode()).hexdigest()


class PageRegion(Model):
    page: Number
    region: Bounds

    @model_validator(mode="after")
    def positive_area(self):
        x0, y0, x1, y1 = self.region
        if x0 >= x1 or y0 >= y1:
            raise ValueError("Select a rectangle with a visible width and height.")
        return self

    def includes(self, other):
        left, top, right, bottom = self.region
        x0, y0, x1, y1 = other.region
        return (
            self.page == other.page
            and left <= x0 < x1 <= right
            and top <= y0 < y1 <= bottom
        )


class InspectPage(Model):
    source: PageSource


class PreviewPage(InspectPage):
    version: Digest
    page: Number


class SetPagePermission(InspectPage):
    version: Digest
    revision: Annotated[StrictInt, Field(ge=0)]
    scope: Literal["none", "regions", "document"]
    regions: list[PageRegion] = Field(default_factory=list)

    @model_validator(mode="after")
    def selected(self):
        if (self.scope == "regions") != bool(self.regions):
            raise ValueError("Only a regional permission contains selected areas.")
        return self

    def covers(self, item):
        return self.scope == "document" or any(area.includes(item) for area in self.regions)


class PageAccess(SetPagePermission):
    total_pages: Number
    title: str


def _resolve(service, owner, study, source):
    def online():
        if not service.config.web_available:
            return False
        with service.database.session() as session:
            return (
                session.scalar(
                    select(ResearchRecord.payload["web_search_enabled"].as_boolean()).where(
                        ResearchRecord.id == study,
                        ResearchRecord.owner_id == owner,
                    )
                )
                is True
            )

    with service.database.session() as session:
        service.require_owner(session, owner, study)
    return page_rendering.resolve(
        service, owner, study, source, allowed=online if source.kind == "web" else None,
    )


def _read(row):
    return PageAccess.model_validate(row.payload) if row else None


def grants(service, owner, study, *, source=None):
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        stmt = select(PagePermissionRow).where(PagePermissionRow.research_id == study)
        if source:
            stmt = stmt.where(PagePermissionRow.source_key == source.key)
        return [_read(row) for row in session.scalars(stmt) if row.payload["scope"] != "none"]


def inspect(service, owner, study, source):
    doc = _resolve(service, owner, study, source)
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        previous = _read(session.get(PagePermissionRow, (study, source.key)))
    if previous and previous.version == doc.version:
        return previous
    return PageAccess(
        source=source, version=doc.version, revision=previous.revision if previous else 0,
        title=doc.title, total_pages=doc.total_pages, scope="none",
    )


def _narrowed(prior, change):
    if prior.scope == "none":
        return False
    if prior.version != change.version or change.scope == "none":
        return True
    if change.scope == "document":
        return False
    return prior.scope == "document" or any(not change.covers(r) for r in prior.regions)


def permit(service, owner, study, change):
    # Even if a book disappears or the network is offline, it must remain
    # possible to withdraw permission. No re-download on withdrawal.
    doc = None
    if change.scope != "none":
        doc = _resolve(service, owner, study, change.source)
        if doc.version != change.version:
            raise ConflictError("原件内容已变化，请重新打开后再授权。")
        if any(r.page > doc.total_pages for r in change.regions):
            raise InvalidInputError("选区不在原件的实际页码范围内。")
    key = change.source.key
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        service.require_owner(session, owner, study)
        row = session.get(PagePermissionRow, (study, key))
        previous = _read(row)
        if change.revision != (row.revision if row else 0):
            raise ConflictError("这份资料的授权已变化，请重新打开后核对。")
        if not doc and (not previous or previous.version != change.version):
            raise ConflictError("没有这一版本的图像授权。")
        if previous and previous.version == change.version and (
            change.scope, change.regions
        ) == (previous.scope, previous.regions):
            return previous
        if row is None:
            row = PagePermissionRow(research_id=study, source_key=key, withdrawn_through=0)
            session.add(row)
        elif _narrowed(previous, change):
            row.withdrawn_through = previous.revision
        saved = PageAccess(
            **change.model_dump(exclude={"revision"}), revision=change.revision + 1,
            title=(doc or previous).title, total_pages=(doc or previous).total_pages,
        )
        row.revision = saved.revision
        row.payload = saved.model_dump(mode="json", exclude_none=True)
        session.commit()
        return saved


def current(database, study, used):
    """Check only previously delivered files, including revoke-then-regrant."""
    if not used:
        return True
    with database.session() as session:
        found = session.execute(select(
            PagePermissionRow.source_key, PagePermissionRow.withdrawn_through,
            PagePermissionRow.revision,
        ).where(
            PagePermissionRow.research_id == study,
            PagePermissionRow.source_key.in_(used),
        )).all()
    return len(found) == len(used) and all(
        cutoff < used[key] <= revision for key, cutoff, revision in found
    )


def require_document(service, owner, study, file_id, version, *, session=None):
    source = PageSource(kind="upload", id=file_id)
    with nullcontext(session) if session is not None else service.database.session() as db:
        service.require_owner(db, owner, study)
        access = _read(db.get(PagePermissionRow, (study, source.key)))
    if not access or access.scope != "document" or access.version != version:
        raise InvalidInputError(
            "本研究尚未允许脚本读取这份图文原件。可先查已有文字或使用已授权的选区。"
        )
    return access.revision


def install_routes(app, service, user):
    CurrentUser = Annotated[object, Depends(user)]
    base = "/api/researches/{research_id}/page-images"

    @app.post(base + "/inspect", response_model=PageAccess, response_model_exclude_none=True)
    def inspect_page_image(research_id: str, body: InspectPage, current: CurrentUser):
        return inspect(service, current.id, research_id, body.source)

    @app.post(base + "/grant", response_model=PageAccess | None, response_model_exclude_none=True)
    def page_grant(research_id: str, body: InspectPage, current: CurrentUser):
        access = grants(service, current.id, research_id, source=body.source)
        return access[0] if access else None

    @app.post(base + "/permission", response_model=PageAccess, response_model_exclude_none=True)
    def set_page_permission(research_id: str, body: SetPagePermission, current: CurrentUser):
        return permit(service, current.id, research_id, body)

    @app.post(base + "/preview", response_class=Response, responses={
        200: {"content": {"image/png": {"schema": {"type": "string", "format": "binary"}}}}
    })
    def preview_page_image(research_id: str, body: PreviewPage, current: CurrentUser):
        doc = _resolve(service, current.id, research_id, body.source)
        if doc.version != body.version:
            raise ConflictError("图页原件内容已变化，请重新打开。")
        return Response(
            content=doc.render(body.page), media_type="image/png",
            headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
        )
