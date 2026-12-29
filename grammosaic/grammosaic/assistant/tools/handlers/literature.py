"""Research search policy and owned reading references over the independent library."""

from research_literature.errors import InvalidQuotation, LiteratureUnavailableError

from grammosaic.assistant.literature import (
    catalogue_literature,
    search_literature,
    study_candidates,
)
from grammosaic.assistant.retrieval_metrics import stage
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.research.evidence_readings import LocatedValue, saved_literature_context
from grammosaic.research.library_readings import library_reading
from grammosaic.research.publication import public_library_reading


def _received(tool, value):
    # Persist the same primary position for the access history and the writing index.
    reading = library_reading({"tool": tool, "data": {"value": value}}, "")
    if reading:
        value = {**value, "source": reading["source"], "reading": reading["reading"]}
    return {"value": value}


class LiteratureTools:
    def catalogue(self, ctx, a):
        if a.include_study and ctx.worker_scope is not None:
            raise ToolFailure(
                "invalid_authorization", "Use the catalogue without private study sources."
            )
        if (
            not a.query.strip()
            and a.categories is None
            and a.work_ids is None
            and a.priority is None
        ):
            return {"items": [], "holdings": self.library().holdings()}
        try:
            response = {"items": catalogue_literature(
                self.library(), **a.model_dump(exclude={"include_study"})
            )}
        except LiteratureUnavailableError:
            if not a.include_study:
                raise
            response = {"items": [], "library_status": "unavailable"}
        if a.include_study:
            response["study_matches"] = list(study_candidates(
                self.service, ctx, a.query, web_enabled="web.fetch" in self.tools,
            ))
        return response

    def lexical(self, ctx, a):
        trace = {}
        items = search_literature(self.library().lexical, {**a.model_dump(), "trace": trace})
        return {"items": [public_library_reading(item) for item in items], "retrieval": trace}

    def hybrid(self, ctx, a):
        with stage("literature_catalogue"):
            library = self.library()
        trace = {}

        def vector():
            return self.retrieval_service().literature_vector(a.query)

        with stage("literature_ranking_and_passages"):
            items = search_literature(
                library.hybrid, {**a.model_dump(), "vector": vector, "trace": trace}
            )
        return {"items": [public_library_reading(item) for item in items], "retrieval": trace}

    def contents(self, ctx, a):
        return _received(
            "literature.contents", public_library_reading(self.library().contents(**a.model_dump()))
        )

    def read(self, ctx, a):
        if a.source_ref:
            self._resolve_reference(ctx, a.source_ref)
            try:
                original, selection = saved_literature_context(
                    self.service, ctx.owner, ctx.research_id, a.source_ref
                )
            except ValueError as error:
                raise ToolFailure("invalid_reference", str(error)) from error
            value = selection.value
            if original["tool"] == "literature.contents" and "content" not in value:
                value = {
                    "source": value["source"],
                    "reading": value["reading"],
                    "content": {k: v for k, v in value.items() if k not in {"source", "reading"}},
                }
            if value["source"].get("kind") not in {"web", "upload"}:
                release = (
                    value["source"].get("release") or original["resource_versions"]["literature"]
                )
                value = public_library_reading(value, release=release)
            return LocatedValue(selection.object_ref, value)
        value = self.library().read(**a.model_dump(exclude={"source_ref"}))
        release = self.resource_versions()["literature"]
        return _received("literature.read", public_library_reading(value, release=release))

    def quote(self, ctx, a):
        try:
            value = self.library().quote(**a.model_dump())
        except InvalidQuotation as exc:
            raise ToolFailure(
                "invalid_reference",
                f"{exc}. Read the unit again and use its text_sha256 and character range.",
            ) from exc
        return _received("literature.quote", public_library_reading(value))
