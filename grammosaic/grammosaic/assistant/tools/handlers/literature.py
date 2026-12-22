"""Research search policy and owned reading references over the independent library."""

from grammosaic.assistant.literature import catalogue_literature, search_literature
from grammosaic.assistant.retrieval_metrics import stage


class LiteratureTools:
    def catalogue(self, ctx, a):
        return {"items": catalogue_literature(self.library(), **a.model_dump())}

    def lexical(self, ctx, a):
        return {"items": search_literature(self.library().lexical, a.model_dump())}

    def hybrid(self, ctx, a):
        with stage("literature_catalogue"):
            library = self.library()
        if library.release.get("empty"):
            return {"items": []}
        def vector():
            return self.retrieval_service().literature_vector(a.query)

        with stage("literature_ranking_and_passages"):
            items = search_literature(library.hybrid, {**a.model_dump(), "vector": vector})
        return {"items": items}

    def contents(self, ctx, a):
        return {"value": self.library().contents(**a.model_dump())}

    def read(self, ctx, a):
        if a.source_ref:
            from grammosaic.app.evidence.references import LocatedValue, saved_literature_context
            from grammosaic.assistant.tools.types import ToolFailure

            self._resolve_reference(ctx, a.source_ref)
            try:
                original, selection = saved_literature_context(
                    self.service, ctx.owner, ctx.research_id, a.source_ref
                )
            except ValueError as error:
                raise ToolFailure("invalid_reference", str(error)) from error
            value = selection.value
            if "context" in value and original["tool"] in {"literature.keyword", "literature.hybrid"}:
                value = {"source": value["source"], "content": value["context"]}
            if value["source"].get("kind") not in {"web", "upload"}:
                release = (
                    value["source"].get("release") or original["resource_versions"]["literature"]
                )
                value = {**value, "source": {**value["source"], "release": release}}
            return LocatedValue(selection.object_ref, value)
        value = self.library().read(**a.model_dump(exclude={"source_ref"}))
        return {
            "value": {
                **value,
                "source": {**value["source"], "release": self.resource_versions()["literature"]},
            }
        }

    def quote(self, ctx, a):
        return {"value": self.library().quote(**a.model_dump())}
