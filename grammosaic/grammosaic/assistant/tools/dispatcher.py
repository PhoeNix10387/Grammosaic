"""Host-injected ownership, frozen inputs, validated dispatch and reusable result identities."""

import hashlib
import json
import logging
import sqlite3
import threading
import time

from pydantic import ValidationError
from research_literature.errors import (
    LiteratureDocumentNotFound,
    LiteratureUnavailableError,
    SemanticRetrievalUnavailable,
)
from research_literature.search.knowledge_base import LiteratureKnowledgeBase

from grammosaic.assistant.tools import contracts as c
from grammosaic.assistant.tools.handlers.actions import ActionTools
from grammosaic.assistant.tools.handlers.activities import ActivityTools
from grammosaic.assistant.tools.handlers.charts import ChartTools
from grammosaic.assistant.tools.handlers.code import CodeTools
from grammosaic.assistant.tools.handlers.context import ContextTools
from grammosaic.assistant.tools.handlers.evidence import EvidenceTools
from grammosaic.assistant.tools.handlers.literature import LiteratureTools
from grammosaic.assistant.tools.handlers.materials import MaterialsTools
from grammosaic.assistant.tools.handlers.records import RecordTools
from grammosaic.assistant.tools.handlers.variables import VariablesTools
from grammosaic.assistant.tools.handlers.workspace import WorkspaceTools
from grammosaic.assistant.tools.registry import register_tools
from grammosaic.assistant.tools.types import (
    Invocation,
    IssuedObservation,
    ToolFailure,
    digest,
    tool_effect,
)
from grammosaic.assistant.tools.worker_scope import check_worker_call
from grammosaic.data.sources.frozen import FrozenAssetChangedError
from grammosaic.errors import (
    AssetChangedError,
    AssetUnavailableError,
    ConflictError,
    InvalidAuthorizationError,
    InvalidInputError,
    NotFoundError,
    StaleVersionError,
    diagnostic,
)
from grammosaic.research.evidence_readings import LocatedValue, original_read, snapshot_location
from grammosaic.research.passages import verification_only

# These tools read pinned sources without depending on the submitted research selection.
REUSABLE_READS = frozenset(
    {
        "web.fetch",
        "variables.keyword",
        "variables.semantic",
        "variables.source.search",
        "variables.read",
        "literature.catalogue",
        "literature.keyword",
        "literature.hybrid",
        "literature.contents",
        "literature.read",
        "literature.quote",
    }
)

LITERATURE_SEARCHES = frozenset({"literature.catalogue", "literature.keyword", "literature.hybrid"})

# These handlers verify an explicit saved input/result or resolve an exact issued location.
FROZEN_IDENTITY_READS = frozenset(
    {
        "evidence.result",
        "code.artifact",
    }
) | REUSABLE_READS

# Both frozen readers and live run/receipt readers resolve their target themselves.
# The latter must query the current object even when an earlier receipt is identical.
SELF_RESOLVING_READS = FROZEN_IDENTITY_READS | {"research.actions", "code.list", "code.read"}


class ResearchTools(
    ActivityTools,
    CodeTools,
    ChartTools,
    MaterialsTools,
    RecordTools,
    WorkspaceTools,
    ContextTools,
    VariablesTools,
    LiteratureTools,
    EvidenceTools,
    ActionTools,
):
    def __init__(self, service, config, retrieval=None, *, allow_web=True):
        self.service, self.evidence, self.config = service, service.evidence, config
        # A catalogue and its passage readers own SQLite connections. A batch
        # may use other threads, but never shares those handles across threads.
        self._readers = threading.local()
        literature = config.literature_root / "current.json"
        search_root = config.variable_search_root or (
            config.runtime_root / "data/foundation-search"
        )
        variables = search_root / "current.json"
        self._variable_pointer_path = variables
        self._literature_pointer = literature.read_bytes() if literature.exists() else None
        self._variable_pointer = variables.read_bytes() if variables.exists() else None
        self.retrieval = retrieval
        self.tools = {}
        self.web_provider = config.web_provider if allow_web and config.web_available else "disabled"
        register_tools(self)

    def descriptors(self):
        return [t.descriptor() for t in self.tools.values()]

    def begin(self, owner, research_id):
        research = self.service.assistant_state(owner, research_id, normalized=True)
        return Invocation(owner, research_id, research)

    def check(self, ctx):
        if ctx.cancelled.is_set():
            raise ToolFailure("cancelled", "Invocation cancelled; late output discarded")

    def read_current(self, ctx):
        self.check(ctx)
        return self.service.assistant_state(ctx.owner, ctx.research_id)

    def check_source(self, name, arguments=None):
        """Check the source actually being read, not every installed research asset."""
        if name == "literature.read" and (arguments or {}).get("source_ref"):
            return  # Owned saved observations do not read the current library release.
        if name.startswith("variables."):
            self.evidence.check()
        if name.startswith("literature."):
            try:
                pointer = (self.config.literature_root / "current.json").read_bytes()
            except FileNotFoundError:
                pointer = None
            if pointer != self._literature_pointer:
                raise ToolFailure("stale_version", "Selected knowledge-base release changed")
        if name not in {"variables.keyword", "variables.semantic", "variables.source.search"}:
            return
        if name in {"variables.keyword", "variables.source.search"}:
            return  # The keyword reader checks its source-bound index independently.
        pointer = self._variable_pointer_path
        if (pointer.read_bytes() if pointer.is_file() else None) != self._variable_pointer:
            raise ToolFailure("stale_version", "Variable release changed")

    @staticmethod
    def read_versions(name, versions, data):
        keys = (
            {"literature"}
            if name.startswith("literature.")
            else {"public_export", "variables", "variable_retrieval_policy"}
            if name in {"variables.keyword", "variables.semantic", "variables.source.search"}
            else {"public_export", "literature"}
            if name == "variables.read" and any(row.get("publication") for row in data.get("items", []))
            else {"public_export"}
            if name.startswith("variables.")
            else set()
        )
        return {key: versions[key] for key in keys if key in versions}

    def resource_versions(self):
        from grammosaic.assistant.variables.index import TEXT_POLICY
        from grammosaic.assistant.variables.representation import REPRESENTATION_POLICY

        return {
            **(
                {"literature": json.loads(self._literature_pointer)["sha256"]}
                if self._literature_pointer
                else {}
            ),
            **(
                {"variables": json.loads(self._variable_pointer)["manifest_sha256"]}
                if self._variable_pointer
                else {}
            ),
            "public_export": hashlib.sha256(self.evidence.manifest_bytes).hexdigest(),
            "variable_retrieval_policy": digest(
                {
                    "representation": REPRESENTATION_POLICY,
                    "text": TEXT_POLICY,
                    "ranking": "basic-definition-bm25-vector-rrf-60-definition-rerank-v1",
                }
            ),
        }

    def saved_read(self, ctx, name, arguments):
        """Find a compatible artifact; source checks follow before it is delivered."""
        if name not in REUSABLE_READS or name not in self.tools:
            return None
        tool = self.tools[name]
        parsed = tool.input.model_validate(arguments, strict=True).model_dump()
        if name == "web.fetch" and parsed["refresh"]:
            return None
        if name == "literature.catalogue" and parsed["include_study"]:
            # New uploads and discoveries may appear within a single turn.
            return None
        saved_source = name == "literature.read" and parsed.get("source_ref")
        versions = self.resource_versions()

        def candidates():
            for ref, row in reversed(ctx.results.items()):
                if name != "web.fetch" or ref not in ctx.loaded_evidence_refs:
                    yield row
            if name == "web.fetch" and ctx.task_id and not ctx.worker_scope:
                from grammosaic.assistant.tasks.source_history import previous_page

                if ref := previous_page(self.service, ctx, parsed["url"]):
                    yield self.saved_result(ctx, ref)

        for value in candidates():
            if (
                value.get("tool") != name
                or value.get("status") != "ok"
                or value.get("research_id") != ctx.research_id
                or (
                    not saved_source
                    and self.read_versions(name, value.get("resource_versions", {}), value.get("data") or {})
                    != self.read_versions(name, versions, value.get("data") or {})
                )
            ):
                continue
            try:
                previous_input = value.get("input")
                if not isinstance(previous_input, dict):
                    continue
                if name in LITERATURE_SEARCHES and not tool.input.model_fields.keys() <= previous_input.keys():
                    # Search observations must explicitly identify the scope and ranking policy.
                    continue
                saved_args = tool.input.model_validate(previous_input, strict=True).model_dump()
                if name == "web.fetch":
                    if verification_only((value.get("data") or {}).get("value")):
                        continue
                    saved_args["refresh"] = False
                if saved_args != parsed:
                    continue
                result = c.ToolResult.model_validate(value, strict=True)
                tool.output.model_validate(result.data, strict=True)
            except ValidationError:
                continue
            if name in {"variables.keyword", "variables.semantic", "variables.source.search"}:
                from grammosaic.assistant.variables.search import candidate_identity

                if any(not candidate_identity(item["card"]["id"]) for item in result.data["items"]):
                    # Saved readings are retained independently of current discovery capabilities.
                    continue
            if result.result_ref:
                if name == "variables.read":
                    changed = False
                    for item in result.data["items"]:
                        current = self.service.source_measurement_reading(item["measurement"]["id"])
                        if (
                            current.measurement_ref.model_dump(mode="json")
                            != item["measurement_ref"]
                            or [ref.model_dump(mode="json") for ref in current.interpretation_refs]
                            != item["interpretation_refs"]
                            or (current.publication.model_dump(mode="json") if current.publication else None)
                            != item.get("publication")
                        ):
                            changed = True
                            break
                    if changed:
                        continue
                return result
        return None

    def check_saved_source(self, ctx, name, arguments, result):
        """Verify the actual source of a reused observation within the current reading scope."""
        if name == "web.fetch":
            return
        if name == "literature.read" and arguments.get("source_ref"):
            self._resolve_reference(ctx, arguments["source_ref"])
            return
        if name.startswith("variables."):
            if name in {"variables.keyword", "variables.semantic", "variables.source.search"}:
                retrieval = self.retrieval_service()
                if name in {"variables.keyword", "variables.source.search"} and callable(
                    getattr(retrieval, "keyword_index", None)
                ):
                    try:
                        retrieval.keyword_index(local_build=True)
                    except sqlite3.Error as exc:
                        raise ValueError("Saved keyword index is unavailable or invalid") from exc
                else:
                    retrieval.check()
            data = result.data
            items = data["items"]
            if name == "variables.read":
                expected = list(dict.fromkeys(arguments["ids"]))
                if [item["measurement"]["id"] for item in items] != expected:
                    raise ValueError("Saved variable identities differ from requested IDs")
            self.evidence.measurements([item["measurement"] for item in items])
            if name != "variables.read":
                for item in items:
                    self.variable_hit(item["card"])
        else:
            library = self.library()
            documents = (
                {item["hit"]["document_id"] for item in result.data["items"]}
                if name in {"literature.keyword", "literature.hybrid"}
                else {arguments["document_id"]}
                if "document_id" in arguments
                else set()
            )
            for identity in sorted(documents):
                with library.reader(identity):
                    pass  # Opening the selected shard checks its checksum; no body re-read.
            if name == "literature.read":
                value = result.data["value"]
                content = value["content"]
                if (
                    value["source"]["document_id"] != arguments["document_id"]
                    or content.get("hit", content)["id"] != arguments["identity"]
                ):
                    raise ValueError("Saved reading identity differs from the requested source")
            if name == "literature.quote":
                value = result.data["value"]
                if any(
                    value[k] != arguments[k] for k in ("document_id", "unit_id", "start", "end")
                ):
                    raise ValueError("Saved quotation locators differ from the request")

    def source_read(self, ctx, name, arguments):
        return self.call(ctx, name, arguments)

    def on_reused_read(self, ctx, result, arguments, started):
        """Persistent task runtimes record reuse without duplicating scientific artifacts."""

    def execute_handler(self, ctx, name, arguments, handler, parsed, *, timing):
        return handler(ctx, parsed)

    def on_tool_completed(self, ctx, name, arguments, result, started, *, timing):
        """Persistent task runtimes journal the outcome of an executed tool."""

    def call(self, ctx, name, arguments):
        started = time.monotonic()
        # This operation's host timings stay out of the observation and its identity.
        timing = {}
        base = dict(
            input=arguments,
            tool=name,
            research_id=ctx.research_id,
            resource_versions=self.resource_versions(),
        )
        validating_arguments = False
        try:
            check_worker_call(ctx, self.tools, name, arguments)
            self.check(ctx)
            tool = self.tools.get(name)
            if tool is None:
                raise ToolFailure("unknown_tool", "Tool is not registered")
            effect = tool_effect(tool, arguments)
            validating_arguments = True
            parsed = tool.input.model_validate(arguments, strict=True)
            validating_arguments = False
            if name in LITERATURE_SEARCHES or (
                name == "research.actions" and parsed.operation_id is None
            ):
                base["input"] = parsed.model_dump()
            if name == "literature.read" and parsed.source_ref:
                base["resource_versions"] = {}
            self.check_source(name, arguments)
            if name in REUSABLE_READS:
                reused = self.saved_read(ctx, name, arguments)
                if reused is not None:
                    self.check_saved_source(ctx, name, arguments, reused)
                    if ctx.cancelled.is_set():
                        raise ToolFailure("cancelled", "Task stopped during read")
                    self.on_reused_read(ctx, reused, arguments, started)
                    ctx.trace.append({"arguments": arguments, "result": reused.model_dump()})
                    return reused
            raw = self.execute_handler(ctx, name, arguments, tool.handler, parsed, timing=timing)
            if effect == "read" and ctx.cancelled.is_set():
                raise ToolFailure("cancelled", "Task stopped during read")
            identity_input = parsed.model_dump(mode="json")
            if name == "evidence.result":
                raw = original_read(parsed.result_ref, raw["value"], ctx.results.get)
                base["input"] = identity_input = {"result_ref": raw.object_ref}
            object_ref = raw.object_ref if isinstance(raw, LocatedValue) else None
            if isinstance(raw, LocatedValue):
                raw = {"value": raw.value}
            data = tool.output.model_validate(raw).model_dump(mode="json")
            # Frozen reads retain their original identity across unrelated workspace edits.
            # The saved envelope still identifies the research, arguments and resource versions.
            if name in FROZEN_IDENTITY_READS or (name == "code.read" and data["value"].get("matching_file")):
                identity = [base]
            elif name == "research.actions" and parsed.operation_id is None:
                # Read live state every time. Its identity changes with the returned state,
                # independently of unrelated edits to the workbench.
                identity = [
                    ctx.research_id,
                    ctx.task_id,
                    ctx.task_generation,
                    name,
                ]
            elif effect == "read":
                identity = [ctx.research_id, name]
            else:
                identity = [ctx.research_id, ctx.research, name]
            ref = "result:" + digest([*identity, identity_input, data])
            overview = name == "literature.catalogue" and (
                data.get("holdings") is not None
                or data.get("study_matches") or data.get("library_status")
            )
            status = "no_matches" if data.get("items") == [] and not overview else "ok"
            if status == "ok" and effect == "read" and object_ref is None:
                object_ref = snapshot_location(ref, data)
            result = c.ToolResult(
                **base,
                status=status,
                result_ref=ref,
                object_ref=object_ref,
                data=data,
            )
        except ToolFailure as e:
            result = c.ToolResult(
                **base, status="error", error=c.ToolError(
                    code=e.code, message=e.message,
                    web_failure=(
                        getattr(e, "reason", None) if e.code == "page_unavailable" else None
                    ),
                )
            )
        except LiteratureDocumentNotFound:
            result = c.ToolResult(
                **base, status="error", error=c.ToolError(
                    code="not_found",
                    message="No selected library document has this ID. Use a document_id from a "
                    "library hit or catalogue entry. For another source, use the original "
                    "reader or its saved evidence reference.",
                ),
            )
        except NotFoundError as exc:
            result = c.ToolResult(
                **base,
                status="error",
                error=c.ToolError(code="not_found", message=str(exc) or "Object not found"),
            )
        except (AssetChangedError, FrozenAssetChangedError) as exc:
            result = c.ToolResult(
                **base,
                status="error",
                data={"public_error": AssetChangedError.code},
                error=c.ToolError(code="invalid_reference", message=str(exc)),
            )
        except SemanticRetrievalUnavailable as exc:
            result = c.ToolResult(
                **base, status="error", error=c.ToolError(
                    code="service_unavailable",
                    message=f"{exc} Keyword lookup and reading a known source are independent capabilities.",
                ),
            )
        except LiteratureUnavailableError as exc:
            result = c.ToolResult(
                **base,
                status="error",
                error=c.ToolError(code="service_unavailable", message=str(exc)),
            )
        except AssetUnavailableError as exc:
            result = c.ToolResult(
                **base,
                status="error",
                data={"public_error": exc.code},
                error=c.ToolError(code="service_unavailable", message=str(exc) or exc.user_message),
            )
        except InvalidAuthorizationError as exc:
            result = c.ToolResult(
                **base,
                status="error",
                error=c.ToolError(
                    code="invalid_authorization", message=str(exc) or exc.user_message
                ),
            )
        except InvalidInputError as exc:
            result = c.ToolResult(
                **base,
                status="error",
                error=c.ToolError(code="invalid_input", message=str(exc) or exc.user_message),
            )
        except ConflictError as exc:
            result = c.ToolResult(
                **base,
                status="error",
                error=c.ToolError(
                    code="stale_version" if isinstance(exc, StaleVersionError) else "conflict",
                    message=str(exc) or exc.user_message,
                ),
            )
        except ValidationError as exc:
            result = c.ToolResult(
                **base,
                status="error",
                error=c.ToolError(
                    code="invalid_input" if validating_arguments else "internal_error",
                    message=(
                        "Arguments do not match the tool contract: "
                        if validating_arguments
                        else "Host output or internal data violates the tool contract: "
                    )
                    + "; ".join(
                        f"{'.'.join(map(str, e['loc']))}: {e['msg']}"
                        for e in exc.errors(include_input=False, include_context=False)
                    ),
                ),
            )
        except (KeyError, ValueError, RuntimeError, OSError) as exc:
            # Only explicit domain errors above identify bad references or resources.
            logging.getLogger(__name__).error("Host tool %s failed (%s)", name, diagnostic(exc))
            result = c.ToolResult(
                **base,
                status="error",
                error=c.ToolError(
                    code="internal_error",
                    message=f"Host tool failed ({type(exc).__name__}); inspect host diagnostics",
                ),
            )
        if self.on_tool_completed(ctx, name, arguments, result, started, timing=timing) is False:
            ctx.cancel()
            result = c.ToolResult(
                **base, status="error",
                error=c.ToolError(code="cancelled", message="Task stopped; late output discarded"),
            )
        elif result.result_ref:
            if result.result_ref not in ctx.results:
                ctx.progress += 1
            ctx.results[result.result_ref] = IssuedObservation(result.model_dump())
            ctx.loaded_evidence_refs.discard(result.result_ref)
            if result.status == "ok" and (
                name == "code.edit"
                or (
                    name == "code.workspace"
                    and arguments.get("action") in {"read", "create", "fork"}
                )
            ):
                script = result.data["value"]
                with ctx.lock:
                    ctx.observed_script_revisions[script["name"]] = script["revision"]
        if name in {"variables.semantic", "literature.hybrid"}:
            if result.error and result.error.code == "service_unavailable":
                ctx.unavailable_tools[name] = result.error.message
            elif result.status in {"ok", "no_matches"}:
                ctx.unavailable_tools.pop(name, None)
        ctx.trace.append({"arguments": arguments, "result": result.model_dump()})
        return result

    def library(self):
        reader = getattr(self._readers, "library", None)
        try:
            if reader is None:
                reader = LiteratureKnowledgeBase(self.config.literature_root)
                self._readers.library = reader
            reader.check()
        except FileNotFoundError as error:
            raise LiteratureUnavailableError(
                "The local literature collection is not available. No search was performed."
            ) from error
        except ValueError as error:
            raise ToolFailure("stale_version", "Selected literature changed") from error
        return reader

    def close(self):
        if reader := getattr(self._readers, "library", None):
            del self._readers.library
            reader.close()

    def retrieval_service(self):
        if self.retrieval is None:
            from grammosaic.assistant.tasks.retrieval import Retrieval

            self.retrieval = Retrieval(self.config, catalog=self.evidence)
        return self.retrieval

    def known_unavailable(self, ctx):
        status = getattr(self.retrieval, "known_unavailable", None)
        return {**(status() if callable(status) else {}), **ctx.unavailable_tools}
