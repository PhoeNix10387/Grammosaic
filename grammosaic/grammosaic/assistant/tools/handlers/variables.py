"""Host-injected ownership, frozen inputs, validated dispatch and reusable result identities."""

from pydantic import model_validator
from research_data.source_catalog import MEASUREMENT_SOURCES

from grammosaic.assistant.tools import contracts as c
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.assistant.variables.search import candidate_identity
from grammosaic.assistant.workflows.contracts import VariableRead, VariableSelection
from grammosaic.errors import StaleVersionError


class VariableSourceRead(VariableSelection):
    document_id: str | None = None
    section_id: str | None = None

    @model_validator(mode="after")
    def selected_source(self):
        if self.document_id is not None and self.section_id is not None:
            raise ValueError("Select one document or section")
        if (self.document_id is not None or self.section_id is not None) and len(self.ids) != 1:
            raise ValueError("A source selector requires exactly one measurement ID")
        return self


class VariablesTools:
    def keyword(self, ctx, a):
        return {
            "items": [
                self.search_hit(x)
                for x in self.retrieval_service().lexical(a.query, a.limit)
                if candidate_identity(x["card"]["id"])
            ]
        }

    def source_keyword(self, ctx, a):
        """Explicit supplementary full-source lookup; never part of default recall."""
        return {
            "items": [
                self.search_hit(hit)
                for hit in self.retrieval_service().lexical(a.query, a.limit, scope="sources")
                if candidate_identity(hit["card"]["id"])
            ]
        }

    def variable_hit(self, descriptor):
        ref = self.evidence.cards.get(descriptor["id"])
        if ref is None or (
            descriptor.get("sha256") is not None and descriptor["sha256"] != ref["sha256"]
        ):
            raise StaleVersionError("Variable search and public evidence differ")
        return {
            "measurement": {"id": descriptor["id"], "sha256": ref["sha256"]},
            "card": {**descriptor, "measurement_id": descriptor["id"]},
        }

    def search_hit(self, hit):
        card = dict(hit["card"])
        identity = card["id"]
        if "read" in card:
            card["read"] = {"tool": "variables.read", "arguments": {"ids": [identity]}}
        matches = []
        for match in hit.get("matches", []):
            match = dict(match)
            read = match.get("read", {})
            arguments = read.get("arguments", {})
            if read.get("tool") == "data_describe":
                if arguments.get("kind") == "section":
                    match["read"] = {
                        "tool": "variables.source",
                        "arguments": {"ids": [identity], "section_id": arguments["identifier"]},
                    }
                else:
                    match["read"] = {"tool": "variables.read", "arguments": {"ids": [identity]}}
            matches.append(match)
        return {
            **self.variable_hit(card),
            "matches": matches,
            "ranking": {key: value for key, value in hit.items() if key not in {"card", "matches"}},
        }

    def semantic(self, ctx, a):
        return {
            "items": [
                self.search_hit(hit)
                for hit in self.retrieval_service().semantic(
                    a.query,
                    a.limit,
                    a.rerank,
                    keywords=a.keywords,
                    rerank_query=a.rerank_query,
                )
                if candidate_identity(hit["card"]["id"])
            ]
        }

    def _catalogue_ids(self, requested):
        ids = list(dict.fromkeys(requested))
        cards = self.evidence.cards
        unknown = [i for i in ids if i not in cards]
        if not unknown:
            return ids
        # A source abbreviation may name a dataset within a database. Offer
        # only exact public codes, without substituting a different measurement.
        codes = dict.fromkeys(i.partition(":")[2] if ":" in i else i for i in unknown)
        candidates = [
            key for code in codes for source in MEASUREMENT_SOURCES
            if (key := f"{source}:{code}") in cards
        ]
        hint = (
            f"Same feature code in the public catalogue: {', '.join(candidates)}. "
            "Check the source before retrying."
            if candidates else "Search the public catalogue for the measurement."
        )
        raise ToolFailure("invalid_reference", f"Use exact database:feature IDs. {hint}")

    def read_variables(self, ctx, a: VariableRead):
        ids = self._catalogue_ids(a.ids)
        result = {
            "items": [
                self.card(
                    ctx,
                    c.CardInput(
                        measurement={k: self.evidence.cards[i][k] for k in ("id", "sha256")}
                    ),
                )["value"]
                for i in ids
            ]
        }
        if a.for_table or a.lookup_objects:
            from grammosaic.data.sources.domain_files import source_schema

            sources = {}
            for identity in ids:
                sources.setdefault(identity.partition(":")[0], []).append(identity)
            assets = self.service.exploration_assets()
            result["source_tables"] = []
            for source, measurements in sources.items():
                directory = source_schema(assets, source) if a.for_table else {"source": source}
                if a.lookup_objects:
                    from grammosaic.research.data_connections import lookup_object_keys

                    directory["object_lookup"] = lookup_object_keys(
                        assets, source, a.lookup_objects, measurement_ids=measurements
                    )
                result["source_tables"].append(directory)
        return result

    def card(self, ctx, a):
        reference = self.evidence.cards.get(a.measurement.id)
        if reference is None or reference["sha256"] != a.measurement.sha256:
            raise ToolFailure(
                "invalid_reference",
                "Variable reference does not match the pinned catalogue. Use "
                "variables.read with an exact database:feature ID present in the "
                "public catalogue; search can locate it. Do not invent checksums.",
            )
        self.evidence.measurements([a.measurement.model_dump()])
        reading = self.service.source_measurement_reading(a.measurement.id).model_dump(mode="json")
        definition = reading.pop("measurement")
        return {
            "value": {
                "measurement": a.measurement.model_dump(),
                "definition": definition,
                **reading,
            }
        }

    def read_variable_sources(self, ctx, a: VariableSourceRead):
        """List source locations, or read one explicitly selected original body."""
        items = []
        for identity in self._catalogue_ids(a.ids):
            reference = self.evidence.cards[identity]
            items.append(
                {
                    "measurement": {key: reference[key] for key in ("id", "sha256")},
                    "source_details": self.service.source_measurement_details(
                        identity, document_id=a.document_id, section_id=a.section_id
                    ),
                }
            )
        return {"items": items}
