"""Host-injected ownership, frozen inputs, validated dispatch and reusable result identities."""

from grammosaic.assistant.tools.types import IssuedObservation, ToolFailure
from grammosaic.errors import NotFoundError
from grammosaic.research.evidence_readings import original_evidence_location, resolve, resolve_owned


class EvidenceTools:
    service = None  # Inline invocation receipts require no storage service.

    def source_directory(self, ctx, args):
        from grammosaic.assistant.tasks.writing_sources import (
            mark_retained_sources,
            saved_source_entries,
        )

        entries = saved_source_entries(
            self.service,
            ctx.owner,
            ctx.research_id,
            current=ctx.results,
            include_leads=args.include_leads,
        )
        mark_retained_sources(entries.values(), ctx.research.get("literature", []))
        return {"items": list(entries.values())}

    def saved_result(self, ctx, root):
        def load(reference):
            if reference in ctx.results:
                return ctx.results[reference]
            from grammosaic.research.evidence_readings import read_saved_evidence

            return read_saved_evidence(self.service, ctx.owner, ctx.research_id, reference)

        artifact = load(root)
        scope = ctx.worker_scope
        original = artifact
        if (scope and scope.get("review")) or artifact.get("tool") == "evidence.result":
            try:
                original, _ = original_evidence_location(artifact, load, root)
            except ValueError as exc:
                raise ToolFailure("invalid_reference", str(exc)) from exc
        if scope and scope.get("review"):
            from grammosaic.assistant.tools.worker_scope import (
                review_report_ids,
                review_saved_source_allowed,
            )

            source_tool = original["tool"]
            if source_tool == "workspace.reference":
                # Discussion attachments may wrap the same restricted author readers.
                attachment = original["data"]["value"]
                source_tool = {
                    "report": "workspace.report.read",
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
        if original and (original.get("tool") or "").startswith("code.") and self.service:
            from grammosaic.research.code_images import evidence_dependencies

            dependencies = evidence_dependencies(self.service, ctx.owner, ctx.research_id, original)
            if dependencies and (pages := getattr(self, "pages", None)) is not None:
                pages.include_documents(dependencies)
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
            return resolve_owned(
                self.service, ctx.owner, ctx.research_id, artifact, ref,
                lookup=lambda key: self.saved_result(ctx, key),
            )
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
        from grammosaic.research.passages import locate

        if a.ignore_spacing and not a.text:
            raise ToolFailure("invalid_input", "Supply the phrase in text to ignore spacing.")
        scoped = any((a.text, a.section, a.page, a.table, a.start_line, a.end_line))
        if (
            scoped == a.outline
            or any(x is not None and not x.strip() for x in (a.text, a.section, a.table))
            or (a.start_line and a.end_line and a.end_line < a.start_line)
        ):
            raise ToolFailure(
                "invalid_input",
                "Supply the saved source reference and either outline=true or a phrase, page, table, section or line range.",
            )
        selected = self._resolve_reference(ctx, a.result_ref)
        root, _, path = a.result_ref.partition("#")
        original = self.saved_result(ctx, root) if path else selected
        try:
            if path:
                # Never widen an item or passage citation to the whole document.
                return {"value": locate(original, a, within=path)}
            origin = (original.get("input") or {}).get("source_ref") if original["tool"] == "literature.read" else None
            if original["tool"] == "evidence.result" or origin:
                address = original.get("object_ref") or origin or original["input"]["result_ref"]
                root, _, path = address.partition("#")
                return {"value": locate(self.saved_result(ctx, root), a, within=path)}
            return {"value": locate(original, a)}
        except ValueError as exc:
            raise ToolFailure("invalid_input", str(exc)) from exc

    def result(self, ctx, a):
        try:
            value = self._resolve_reference(ctx, a.result_ref)
        except NotFoundError as error:
            raise NotFoundError(
                "Tool evidence reference not found. evidence.result accepts previously "
                "issued tool result_ref values. Read a named scientific item with "
                "code.artifact or a run with code.read to obtain its evidence reference."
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

    def validate_claim(self, ctx, claim, *, frozen=None):
        # Provenance is a property of the located data, not of a tool's name or generated prose.
        refs = list(dict.fromkeys(claim.evidence_refs))
        claim.citation_issues = []
        for ref in refs:
            if frozen and ref in frozen:
                continue
            try:
                self._resolve_reference(ctx, ref)
            except (NotFoundError, ToolFailure):
                claim.citation_issues.append("Evidence location is unavailable: " + ref)
        claim.citation_status = (
            "unresolved" if claim.citation_issues else "resolved" if refs else "not_applicable"
        )
