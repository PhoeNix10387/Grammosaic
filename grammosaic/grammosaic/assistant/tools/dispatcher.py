"""Host-injected ownership, frozen inputs, validated dispatch and reusable result identities."""

import hashlib
import json
import logging
import sqlite3
import time

from pydantic import ValidationError
from research_literature.errors import (
    LiteratureDocumentNotFound,
    LiteratureUnavailableError,
    SemanticRetrievalUnavailable,
)
from research_literature.search.knowledge_base import LiteratureKnowledgeBase

from grammosaic.app.evidence.references import LocatedValue, original_read, snapshot_location
from grammosaic.app.preparations.review import FrozenAccessError
from grammosaic.assistant.tools import contracts as c
from grammosaic.assistant.tools.handlers.actions import ActionHandoff, ActionTools, handed_off
from grammosaic.assistant.tools.handlers.activities import ActivityTools
from grammosaic.assistant.tools.handlers.analysis import AnalysisTools
from grammosaic.assistant.tools.handlers.charts import ChartTools
from grammosaic.assistant.tools.handlers.code import CodeTools
from grammosaic.assistant.tools.handlers.context import ContextTools
from grammosaic.assistant.tools.handlers.evidence import EvidenceTools
from grammosaic.assistant.tools.handlers.frozen_reviews import FrozenReviewTools
from grammosaic.assistant.tools.handlers.literature import LiteratureTools
from grammosaic.assistant.tools.handlers.materials import MaterialsTools
from grammosaic.assistant.tools.handlers.preparations import PreparationTools
from grammosaic.assistant.tools.handlers.records import RecordTools
from grammosaic.assistant.tools.handlers.variables import VariablesTools
from grammosaic.assistant.tools.handlers.wide_inclusion import WideInclusionTools
from grammosaic.assistant.tools.handlers.workspace import WorkspaceTools
from grammosaic.assistant.tools.registry import register_tools
from grammosaic.assistant.tools.types import Invocation, IssuedObservation, ToolFailure, digest, public, tool_effect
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
)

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
        "analysis.input",
        "analysis.result",
        "analysis.predictive",
        "analysis.measurement",
        "analysis.contributions",
        "analysis.location",
        "analysis.family_options",
        "analysis.family_comparison",
        "analysis.model_comparison",
        "evidence.result",
        "code.artifact",
    }
) | REUSABLE_READS

# Both frozen readers and live job/receipt readers resolve their target themselves.
# The latter must query the current object even when an earlier receipt is identical.
SELF_RESOLVING_READS = FROZEN_IDENTITY_READS | {"analysis.job", "research.actions", "code.list", "code.read"}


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
    PreparationTools,
    AnalysisTools,
    FrozenReviewTools,
    WideInclusionTools,
    ActionTools,
):
    def __init__(self, service, config, retrieval=None, *, preparations=None, allow_web=True):
        self.service, self.evidence, self.config = service, service.evidence, config
        self._library = None
        literature = config.literature_root / "current.json"
        search_root = config.variable_search_root or (
            config.runtime_root / "data/foundation-search"
        )
        variables = search_root / "current.json"
        self._variable_pointer_path = variables
        self._literature_pointer = literature.read_bytes() if literature.exists() else None
        self._variable_pointer = variables.read_bytes() if variables.exists() else None
        self.retrieval = retrieval
        self.preparations = preparations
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
            if (
                self.config.literature_root / "current.json"
            ).read_bytes() != self._literature_pointer:
                raise ToolFailure("stale_version", "Selected knowledge-base release changed")
        if name not in {"variables.keyword", "variables.semantic", "variables.source.search"}:
            return
        if name in {"variables.keyword", "variables.source.search"}:
            return  # The keyword reader checks its source-bound index independently.
        pointer = self._variable_pointer_path
        if (pointer.read_bytes() if pointer.is_file() else None) != self._variable_pointer:
            raise ToolFailure("stale_version", "Variable release changed")

    @staticmethod
    def read_versions(name, versions):
        keys = (
            {"literature"}
            if name.startswith("literature.")
            else {"public_export", "variables", "variable_retrieval_policy"}
            if name in {"variables.keyword", "variables.semantic", "variables.source.search"}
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
                    and self.read_versions(name, value.get("resource_versions", {}))
                    != self.read_versions(name, versions)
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
                    getattr(retrieval, "_foundation_lexical", None)
                ):
                    try:
                        retrieval._foundation_lexical()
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

    def execute_handler(self, ctx, name, arguments, handler, parsed):
        return handler(ctx, parsed)

    def on_tool_completed(self, ctx, name, arguments, result, started):
        """Persistent task runtimes journal the outcome of an executed tool."""

    def call(self, ctx, name, arguments):
        started = time.monotonic()
        base = dict(
            input=arguments,
            tool=name,
            research_id=ctx.research_id,
            evidence=ctx.research["evidence"],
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
            raw = self.execute_handler(ctx, name, arguments, tool.handler, parsed)
            if effect == "read" and ctx.cancelled.is_set():
                raise ToolFailure("cancelled", "Task stopped during read")
            identity_input = parsed.model_dump(mode="json")
            if name == "evidence.result":
                raw = original_read(parsed.result_ref, raw["value"], ctx.results.get)
                base["input"] = identity_input = {"result_ref": raw.object_ref}
            object_ref = raw.object_ref if isinstance(raw, LocatedValue) else None
            if isinstance(raw, LocatedValue):
                raw = {"value": raw.value}
            data = public(tool.output.model_validate(raw).model_dump(mode="json"))
            if effect == "research_action" and handed_off(data["value"]):
                receipt = data["value"]
                if (
                    receipt["research_id"] != ctx.research_id
                    or receipt["origin"]["task_id"] != ctx.task_id
                    or receipt["origin"]["generation"] != ctx.task_generation
                ):
                    raise ValueError("Action receipt differs from the original invocation")
                # The authoritative transaction already stopped this task. No late artifact,
                # model repair or second execution may be attempted on the old generation.
                raise ActionHandoff(receipt)
            # Frozen reads retain their original identity across unrelated workspace edits.
            # The saved envelope still identifies the research, arguments and resource versions.
            if name in FROZEN_IDENTITY_READS or (name == "code.read" and data["value"].get("matching_file")):
                identity = [base]
            elif name == "research.actions" and parsed.operation_id is None:
                # Read live state every time. Its identity changes with the returned state,
                # independently of unrelated edits to the workbench.
                identity = [
                    ctx.research_id,
                    ctx.research["evidence"],
                    ctx.task_id,
                    ctx.task_generation,
                    name,
                ]
            elif effect == "read":
                identity = [ctx.research_id, base["evidence"], name]
            else:
                identity = [ctx.research_id, ctx.research, name]
            ref = "result:" + digest([*identity, identity_input, data])
            if name == "analysis.predictive" and data["value"].get("edition"):
                from grammosaic.assistant.workflows.predictive_feedback import bind_predictive_readers

                data = {"value": bind_predictive_readers(data["value"], ref)}
            status = "no_matches" if data.get("items") == [] else "ok"
            if status == "ok" and effect == "read" and object_ref is None:
                object_ref = snapshot_location(ref, data)
            result = c.ToolResult(
                **base,
                status=status,
                result_ref=ref,
                object_ref=object_ref,
                data=data,
            )
        except FrozenAccessError as e:
            message = "Owned frozen reading was rejected"
            if e.status_code == 422:
                code = "invalid_input"
            elif e.status_code == 503:
                code = "service_unavailable"
            elif e.code == "preparation_not_ready":
                code = "conflict"
                message = "The original preparation is not ready. Read its current status."
            else:
                code = "stale_version"
            result = c.ToolResult(
                **base,
                status="error",
                data={
                    "public_error": e.code,
                    "public_issues": [issue.model_dump(mode="json") for issue in e.issues],
                },
                error=c.ToolError(code=code, message=message),
            )
        except ToolFailure as e:
            result = c.ToolResult(
                **base, status="error", error=c.ToolError(code=e.code, message=e.message)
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
            logging.getLogger(__name__).exception("Host tool %s failed", name)
            result = c.ToolResult(
                **base,
                status="error",
                error=c.ToolError(
                    code="internal_error",
                    message=f"Host tool failed ({type(exc).__name__}); inspect host diagnostics",
                ),
            )
        if self.on_tool_completed(ctx, name, arguments, result, started) is False:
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
        if self._library is None:
            self._library = LiteratureKnowledgeBase(self.config.literature_root)
        try:
            self._library.check()
        except ValueError as error:
            raise ToolFailure("stale_version", "Selected literature changed") from error
        return self._library

    def close(self):
        if self._library:
            self._library.close()

    def retrieval_service(self):
        if self.retrieval is None:
            from grammosaic.assistant.tasks.retrieval import Retrieval

            self.retrieval = Retrieval(self.config, catalog=self.evidence)
        return self.retrieval

    def known_unavailable(self, ctx):
        status = getattr(self.retrieval, "known_unavailable", None)
        return {**(status() if callable(status) else {}), **ctx.unavailable_tools}
