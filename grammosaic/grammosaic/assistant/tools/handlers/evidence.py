"""Host-injected ownership, frozen inputs, validated dispatch and reusable result identities."""

from grammosaic.app.evidence.references import original_evidence_location, resolve, resolve_owned
from grammosaic.assistant.tools.types import IssuedObservation, ToolFailure
from grammosaic.errors import NotFoundError


class EvidenceTools:
    service = None  # Inline invocation receipts require no storage service.

    def source_directory(self, ctx, _):
        from grammosaic.assistant.tasks.writing_sources import (
            distinct_passages, mark_retained_sources, saved_source_entries, source_entries,
        )

        entries = saved_source_entries(self.service, ctx.owner, ctx.research_id)
        entries.update(source_entries(ctx.results))
        entries = distinct_passages(entries)
        mark_retained_sources(entries.values(), ctx.research.get("literature", []))
        return {"items": list(entries.values())}

    def saved_result(self, ctx, root):
        def load(reference):
            if reference in ctx.results:
                return ctx.results[reference]
            from grammosaic.assistant.tasks.session import saved_evidence

            return saved_evidence(self.service, ctx.owner, ctx.research_id, reference)

        artifact = load(root)
        scope = ctx.worker_scope
        if scope and scope.get("review"):
            from grammosaic.assistant.tools.worker_scope import (
                review_report_ids,
                review_saved_source_allowed,
            )

            try:
                original, _ = original_evidence_location(artifact, load, root)
            except ValueError as exc:
                raise ToolFailure("invalid_reference", str(exc)) from exc
            source_tool = original["tool"]
            if source_tool == "workspace.reference":
                # Discussion attachments may wrap the same restricted author readers.
                attachment = original["data"]["value"]
                source_tool = {
                    "report": "workspace.report.read",
                    "plan": "workspace.plan.read",
                    "research_path": "workspace.path.read",
                    "activity": "workspace.activity.read",
                }.get(attachment["kind"], source_tool)
            report_id = original.get("input", {}).get("report_id")
            if original["tool"] == "workspace.reference" and source_tool == "workspace.report.read":
                report_id = attachment.get("request", {}).get("report_id")
            if not review_saved_source_allowed(scope, source_tool) or (
                source_tool == "workspace.report.read" and report_id not in review_report_ids(scope)
            ):
                raise ToolFailure(
                    "invalid_authorization",
                    "This source is outside the current scientific review reading. "
                    "Cite the available definition, input, result or review summary.",
                )
        if root not in ctx.results:
            ctx.results[root] = artifact
            ctx.loaded_evidence_refs.add(root)
        return artifact

    def _resolve_reference(self, ctx, ref):
        root = ref.partition("#")[0]
        scope = ctx.worker_scope
        if scope and scope.get("review"):
            supplied = [
                reference
                for node in scope["review"]["facts"]["nodes"].values()
                for reference in node.get("evidence_refs", [])
            ]
            if scope.get("review_stage") == "informed":
                supplied.extend(scope.get("informed_evidence_refs", []))
            # The canonical address of a selection already issued by a permitted
            # reader grants access to that selection and its descendants only.
            supplied.extend(
                reading["object_ref"] for key, reading in ctx.results.items()
                if isinstance(reading, IssuedObservation) and key not in ctx.loaded_evidence_refs
                and reading.get("status") == "ok"
                and reading.get("object_ref") and reading.get("tool") in {"literature.read", "evidence.result"}
            )
            issued_here = root in ctx.results and root not in ctx.loaded_evidence_refs
            if not issued_here and not any(
                ref == reference or ref.startswith(reference + ("/" if "#" in reference else "#/"))
                for reference in supplied
            ):
                raise ToolFailure(
                    "invalid_authorization",
                    "Independent review may read only its supplied evidence locations or "
                    "receipts issued by its own permitted readers; parent paths are outside scope.",
                )
        artifact = self.saved_result(ctx, root)
        if artifact["status"] == "no_matches":
            raise ToolFailure(
                "insufficient_evidence",
                f"{artifact['tool']} returned no matches within that query. "
                "This receipt contains no matching source to cite.",
            )
        if artifact["status"] == "error":
            code = (artifact.get("error") or {}).get("code")
            reason = f" ({code})" if code else ""
            raise ToolFailure(
                "insufficient_evidence",
                f"{artifact['tool']} failed{reason}. No source observation was obtained.",
            )
        try:
            return resolve_owned(self.service, ctx.owner, ctx.research_id, artifact, ref)
        except (KeyError, IndexError, ValueError, TypeError) as error:
            # Point at an existing payload location; never widen a reviewer's scoped grant.
            hint = ""
            if not (scope and scope.get("review")):
                pointer = ref.partition("#")[2]
                # Readers expose either a single value or a collection; write receipts can
                # retain an authored field only in the original input. Look for the same
                # suffix at the actual envelope boundaries, not inside unrelated objects.
                prefix = next((p for p in ("/data/value/", "/data/", "/input/") if pointer.startswith(p)), None)
                if pointer == "/detail_reads" or pointer.startswith("/detail_reads/"):
                    from grammosaic.assistant.workflows.tool_feedback import compact

                    if compact(artifact).get("detail_reads"):
                        hint = (
                            " detail_reads is a display directory. Use the arguments.result_ref from "
                            "one of its entries directly, or reopen the original reader to see the links."
                        )
                if prefix:
                    suffix = pointer[len(prefix):]
                    candidates = []
                    for base in ("/data/value/", "/data/", "/input/"):
                        if base == prefix:
                            continue
                        candidate = root + "#" + base + suffix
                        try:
                            resolve({root: artifact}, candidate)
                        except (KeyError, IndexError, ValueError, TypeError):
                            continue
                        candidates.append(candidate)
                    if len(candidates) == 1:
                        hint = f" Exact location: {candidates[0]}."
            raise ToolFailure(
                "invalid_reference",
                "Original tool evidence exists, but the requested JSON pointer is unavailable. "
                "Read its parent or root, or use an exact pointer returned by the reader; "
                "do not guess a replacement path." + hint,
            ) from error

    def find_passages(self, ctx, a):
        term = a.text.strip().casefold()
        if not term or "#" in a.result_ref:
            raise ToolFailure("invalid_input", "Use the original receipt root and nonblank text.")
        original = self._resolve_reference(ctx, a.result_ref)
        page = original.get("data", {}).get("value") or {}
        tool = original.get("tool")
        field = {"web.fetch": "passages", "literature.contents": "units"}.get(tool)
        if not field or not isinstance(page.get(field), list):
            raise ToolFailure(
                "invalid_input",
                "Use a web.fetch receipt with passages or literature.contents(view=units). "
                "For other receipt types, evidence.result opens their saved contents. "
                "To locate wording beyond a saved excerpt, read units from the original document.",
            )
        matches = []
        originals = {}
        for index, unit in enumerate(page[field]):
            text = unit if field == "passages" else unit.get("text")
            if isinstance(text, str) and term in text.casefold():
                pointer = f"{a.result_ref}#/data/value/{field}/{index}"
                reference = pointer if field == "passages" else pointer + "/text"
                matches.append(reference)
                if a.include_text:
                    originals[reference] = text
        return {
            "value": {
                "matched_passages": matches,
                **({"original_text": originals} if a.include_text else {}),
                "searched_units": len(page[field]),
                "scope": "literal matches within this saved receipt only",
                "reading_note": (
                    "Use a matched_passages reference for the wording actually returned. "
                    "A match in an abstract supports only that abstract's wording. "
                    "An empty match list does not establish absence from the publication."
                ),
            }
        }

    def result(self, ctx, a):
        try:
            value = self._resolve_reference(ctx, a.result_ref)
        except NotFoundError as error:
            raise NotFoundError(
                "Tool evidence reference not found. evidence.result accepts previously "
                "issued tool result_ref values, not application saved-result handles or "
                "scientific content result IDs. To read an unread fitted result, call "
                "analysis.result with its actual result_id (application handle) first; "
                "then use the returned result_ref."
            ) from error
        return {"value": value}

    def references(self, ctx, refs):
        if not refs:
            raise ToolFailure("invalid_reference", "Use result references issued in this research")
        for index, ref in enumerate(refs):
            try:
                self._resolve_reference(ctx, ref)
            except NotFoundError as error:
                raise ToolFailure(
                    "invalid_reference",
                    f"Select an issued valid evidence location in this research. "
                    f"evidence_refs[{index}]={ref!r} has no owned result receipt. "
                    "Use the result_ref returned by the intended saved reader.",
                ) from error
            except ToolFailure as error:
                if error.code != "invalid_reference":
                    raise
                root = ref.partition("#")[0]
                raise ToolFailure(
                    error.code,
                    f"evidence_refs[{index}]={ref!r}. {error.message} "
                    f"Use evidence.result(result_ref={root!r}) to inspect the saved receipt "
                    "when its full scope is available.",
                ) from error

    def validate_claim(self, ctx, claim):
        # Provenance is a property of the located data, not of a tool's name or generated prose.
        refs = list(dict.fromkeys([*claim.evidence_refs, *claim.analysis_fact_refs]))
        claim.citation_issues = []
        for ref in refs:
            try:
                self._resolve_reference(ctx, ref)
            except (NotFoundError, ToolFailure):
                claim.citation_issues.append("Evidence location is unavailable: " + ref)
        claim.citation_status = (
            "unresolved" if claim.citation_issues else "resolved" if refs else "not_applicable"
        )
