"""Resolve the reading subject once, independently of thread history and write authority."""

from dataclasses import dataclass

from grammosaic.assistant.tasks.memory import discussion_targets
from grammosaic.research.cited_objects import original_reader
from grammosaic.research.discussion_contracts import evidence_references
from grammosaic.research.inquiry import AnalysisReading, QuestionReading
from grammosaic.research.objects import RecordTarget


def analysis_use(use, focus, version, index, *, include_short=False):
    """Short positions are directly readable. Large lists stay on the immutable revision."""
    from grammosaic.assistant.workflows.object_facts import large_code_position

    if not (table := use.get("table")):
        return dict(use)
    view = {k: v for k, v in use.items() if k != "table"}
    if focus and version and (position := large_code_position(table)):
        saved = QuestionReading(
            kind="question_use", question_id=focus, version=version, use_index=index
        )
        view["table_read"] = {
            "tool": "workspace.read",
            "arguments": {"part": "evidence", "target": saved.model_dump()},
        }
        view["position"] = position
        return view
    if include_short:
        return dict(use)
    reading = AnalysisReading.model_validate(table)
    view["table_read"] = original_reader(reading.target().model_dump(exclude_none=True))
    return view


def _pairing_readers(choice, focus):
    if scenario := choice.get("scenario_ref"):
        return {
            **choice,
            "read": {
                "tool": "exploration.pairing",
                "arguments": {"view": "overview", "scenario_ref": scenario},
            },
            "changes_read": {
                "tool": "exploration.pairing",
                "arguments": {"view": "changes", "scenario_ref": scenario},
            },
        }
    return {
        **choice,
        "read": {
            "tool": "exploration.sample",
            "arguments": {"view": "overview", "sample_ref": choice["sample_ref"]},
        },
        "history_read": {
            "tool": "workspace.read",
            "arguments": {"part": "judgments", "question_id": focus, "mode": "changes"},
        },
    }


def _sample_checks(inquiry, targets):
    """Losses are traced on the parent population. Keep exact selections in original readers."""
    direct = [
        target["id"] for target in targets
        if target["kind"] == "common_sample"
        or (target["kind"] == "observation" and target.get("source_record"))
    ]
    refs = list(inquiry.get("sample_refs", ()))
    refs.extend(choice["sample_ref"] for choice in inquiry.get("pairings", ()))
    checks = {}
    for ref in [*refs, *direct]:
        parent = ref.removesuffix("/exact_glottocode")
        if parent not in checks:
            checks[parent] = {
                "sample_ref": parent,
                "basis": "original_sample",
                "formation_read": {
                    "tool": "exploration.sample",
                    "arguments": {"view": "formation", "sample_ref": parent},
                },
                "candidates_read": {
                    "tool": "exploration.diagnose",
                    "arguments": {"view": "overview", "sample_ref": parent},
                },
            }
        if ref != parent and ref not in direct:
            checks[parent]["selection_read"] = {
                "tool": "exploration.sample",
                "arguments": {"view": "overview", "sample_ref": ref},
            }
    return list(checks.values())


def question_targets(inquiry):
    """Read the same declared objects whether the question is active or opened on demand."""
    for use in inquiry.get("analyses", []):
        yield RecordTarget(kind="analysis", id=use["analysis_id"])
        if table := use.get("table"):
            yield AnalysisReading.model_validate(table).target()
    adopted = inquiry.get("adopted") or {}
    if identity := adopted.get("analysis_id"):
        yield RecordTarget(kind="analysis", id=identity)
    if basis := adopted.get("basis"):
        yield RecordTarget.model_validate(basis)
    for use in inquiry.get("evidence_uses", []):
        yield RecordTarget.model_validate(use["target"])


def include_sources(inquiry, addresses, reads):
    """Origin tables are evidence of lineage. They do not identify individual contributors."""
    tables, samples = {}, {}
    for item in reads.sources({"evidence_objects": addresses}):
        if sample := item.get("sample_ref"):
            samples[sample] = None
        if item.get("kind") != "upload" or not item.get("upload_sha256"):
            continue
        if file_id := item.get("upload_id"):
            tables[file_id] = {
                "filename": item.get("upload_name") or item["name"],
                "read": {"tool": "research.files", "arguments": {"file_id": file_id}},
            }
    if tables:
        inquiry["source_tables"] = list(tables.values())
    if samples:
        inquiry["sample_refs"] = list(samples)


def _version_read(ref):
    return {
        "tool": "measurement.read",
        "arguments": {"material_id": ref["id"], "adoption_digest": ref["digest"]},
    }


def working_material(material):
    """The mutable material is a separate reading, never an implicit question decision."""
    from grammosaic.assistant.workflows.object_facts import condition_value

    return {
        "name": material["name"],
        "included_codes": condition_value(material.get("included_codes")),
        "scope": {
            key: condition_value(value) for key, value in (material.get("scope") or {}).items()
            if value is not None and (value != [] or not key.startswith("excluded_"))
        },
        "current_read": _version_read(material["adoption"]),
    }


def basis_readers(inquiry, focus, version, *, answer_targets=(), materials=()):
    """Use identical readers for the current subject and a different question read on demand."""
    view = {}
    if tables := inquiry.get("source_tables"):
        view["source_tables"] = tables
    targets = list(answer_targets)
    if "adopted" in inquiry:
        adopted = dict(inquiry["adopted"])
        if basis := adopted.pop("basis", None):
            adopted["basis_read"] = original_reader(basis)
            targets.append(basis)
        view["adopted"] = adopted
    if "analyses" in inquiry:
        view["analyses"] = [
            analysis_use(item, focus, version, index)
            for index, item in enumerate(inquiry["analyses"])
        ]
    if "evidence_uses" in inquiry:
        targets.extend(use["target"] for use in inquiry["evidence_uses"])
        view["evidence_uses"] = [
            {**{k: v for k, v in use.items() if k != "target"},
             "read": original_reader(use["target"])}
            for use in inquiry["evidence_uses"]
        ]
    if "material_uses" in inquiry:
        # Compare only the linked materials. Several versions can share an ID,
        # and even the candidate can differ from the one currently being edited.
        current = {m["id"]: m for m in materials if m.get("adoption")}
        versions = {}
        view["material_uses"] = []
        for use in inquiry["material_uses"]:
            ref = use["adoption"]
            item = {k: v for k, v in use.items() if k != "adoption"}
            item["read"] = _version_read(ref)
            if material := current.get(ref["id"]):
                item["is_working_version"] = material["adoption"]["digest"] == ref["digest"]
                if not item["is_working_version"]:
                    versions[ref["id"]] = material
            view["material_uses"].append(item)
        if versions:
            view["working_materials"] = [working_material(m) for m in versions.values()]
    if "pairings" in inquiry:
        view["pairings"] = [_pairing_readers(choice, focus) for choice in inquiry["pairings"]]
    if checks := _sample_checks(inquiry, targets):
        view["sample_checks"] = checks
    return view


def _judgment_read(question_id):
    return {
        "tool": "workspace.read",
        "arguments": {"part": "judgments", "question_id": question_id},
    }


def inquiry_readers(inquiry, *, materials=()):
    """Present the question's adopted basis and tables as directly callable readers."""
    view = dict(inquiry)
    view.pop("sample_refs", None)
    if focus := inquiry.get("focus"):
        view["read"] = _judgment_read(focus)
    if questions := inquiry.get("questions"):
        links = {
            "finding_counts", "analysis_links", "evidence_links", "material_links",
            "comparison_count",
        }
        view["questions"] = [
            {**q, "read": _judgment_read(q["id"])} if links.intersection(q) else q
            for q in questions
        ]
    version = next(
        (q["version"] for q in inquiry.get("questions", []) if q["id"] == focus), None
    )
    view.update(basis_readers(inquiry, focus, version, materials=materials))
    return view


def link_findings(inquiry, memory):
    """Keep the local decision, pointing at identical wording only if it is visible."""
    visible = {record["id"]: record for record in memory.get("entries", [])}
    findings = []
    for finding in inquiry["findings"]:
        record = visible.get(finding["id"], {})
        if record.get("summary") and record["summary"] == finding.get("summary"):
            finding = {**finding, "wording_from": "research_memory.entries[id]"}
            for key in ("summary", "basis", "qualification"):
                if finding.get(key) == record.get(key):
                    finding.pop(key, None)
        findings.append(finding)
    return {**inquiry, "findings": findings}


@dataclass(frozen=True)
class JudgmentRead:
    call_id: str | None
    version: int
    decisions: dict[str, str]


class PairingReadScope:
    """Relate the actual frozen population to the current question, once per delivery."""

    def __init__(self, inquiry, handles):
        self.focus = inquiry.get("focus")
        self.handles = handles
        self.choices = {
            self._identity(choice): choice for choice in inquiry.get("pairings", ())
            if self.focus and choice.get("basis") == "adopted_scenario"
        }
        self.shown = set()

    def _identity(self, source):
        return self.handles.decode_object(source, "sample_ref", source["sample_ref"])

    def describe(self, source):
        if not self.choices or not source or not source.get("sample_ref"):
            return None
        actual = self._identity(source)
        parent = actual.removesuffix("/exact_glottocode")
        choice = self.choices.get(parent)
        if not choice or actual in self.shown:
            return None
        if source.get("scenario_ref") == choice["scenario_ref"]:
            return None
        self.shown.add(actual)
        scope = {
            "computed_on": source["sample_ref"],
            "question_id": self.focus,
            "changes_read": choice["changes_read"],
        }
        if parent != actual:
            # Filtering the baseline can yield exactly the adopted membership.
            # The parent relationship alone does not establish a difference.
            return {
                **scope,
                "filtered_from": choice["sample_ref"],
                "match_filter": "exact_glottocode",
                "adopted_on_parent": choice["scenario_ref"],
            }
        return {**scope, "adopted_scenario_not_applied": choice["scenario_ref"]}


def observe_judgments(reads, call_id, receipt):
    """Remember only direct question reads, never citations or saved report snapshots."""
    if receipt.get("tool") != "workspace.read" or receipt.get("status") != "ok":
        return
    view = (receipt.get("data") or {}).get("judgments")
    if not view:
        return
    qid = view["question_id"]
    # Each successful read replaces the whole question, including a now-empty list.
    decisions = {
        item["record_id"]: item["decision_id"]
        for item in view["answers"]
        if item["question_id"] == qid and item["status"] in {"current", "pending"}
    }
    reads[qid] = JudgmentRead(call_id, view["version"], decisions)


def visible_direction(frame):
    """Bind a proposed change to the question and decision versions shown for this step."""
    inquiry = frame.get("inquiry") or {}
    focus = inquiry.get("focus")
    decisions = {}
    # An analysis can serve several questions without selecting any one of them.
    # Each use of the same record has its own independently changing decision.
    for entry in (frame.get("research_memory") or {}).get("entries", []):
        for use in entry.get("question_uses", []):
            if use["status"] != "history":
                decisions.setdefault(use["question_id"], {})[entry["id"]] = use["decision_id"]
    if focus:
        for finding in inquiry.get("findings", []):
            decisions.setdefault(focus, {})[finding["id"]] = finding["decision_id"]
    return {
        "focus": focus,
        "versions": {q["id"]: q["version"] for q in inquiry.get("questions", [])},
        "decisions": decisions,
    }


def include_judgment_reads(direction, reads):
    """A read can supply missing decision versions, never advance the question itself."""
    decisions = dict(direction["decisions"])
    for qid, read in reads.items():
        if read.decisions and direction["versions"].get(qid) == read.version:
            decisions[qid] = {**read.decisions, **decisions.get(qid, {})}
    return {**direction, "decisions": decisions}


def _prior_visualization_reader(request, event_id):
    """Keep the selected population. A whole chart cannot stand in for a comparison."""
    from grammosaic.assistant.tasks.object_readings import visualization_reader
    from grammosaic.assistant.workflows.tabular_feedback import compact_table

    reader = visualization_reader(request)
    if event_id and any(
        not compact_table(reader["arguments"].get(k) or []) for k in ("object_keys", "site_indices")
    ):
        return {
            "tool": "workspace.activity.source",
            "arguments": {"kind": "message", "id": str(event_id)},
        }
    return reader


def _prior_product_readers(refs, targets, snapshot, event_id):
    """Recover version and selection details that a generic discussion target lacks."""
    requests = [ref.get("request", ref) for ref in refs]
    for target in targets:
        if target.kind == "visualization":
            views = [r for r in requests if r.get("visualization_id") == target.id]
            for view in views or [{"visualization_id": target.id}]:
                yield _prior_visualization_reader(view, event_id)
        elif target.kind == "reduction":
            fits = [r for r in requests if r.get("calculation_id") == target.id]
            for fit in fits or [{}]:
                yield {
                    "tool": "workspace.reduction.read",
                    "arguments": {"calculation_id": target.id},
                    **({"component_index": index} if (index := fit.get("component_index")) else {}),
                }
    # Materials of a saved view are read with it. Only directly selected
    # materials get separate readers, pinned to the edition at send time.
    for ref, request in zip(refs, requests, strict=True):
        source = request.get("source") or {}
        if ref["kind"] == "project":
            from grammosaic.assistant.project_readings import project_reader

            yield project_reader(request["project_id"], request["revision"])
            continue
        if ref["kind"] in {"processing_draft", "exploration"}:
            if "request" in ref:
                query = ref.get("read_query")
            elif ref["kind"] == "processing_draft":
                from grammosaic.research.objects import ProcessingDraftContent

                selected = ProcessingDraftContent.model_validate(request["draft"]).read_query()
                query = selected.model_dump(mode="json") if selected else None
            else:
                query = request["query"]
            if event_id and (ref.get("members") or not query):
                yield {
                    "tool": "workspace.activity.source",
                    "arguments": {"kind": "message", "id": str(event_id)},
                }
            elif query and query.get("input_materials"):
                yield {"tool": "exploration.read", "arguments": {"query": query}}
            continue
        if ref["kind"] == "material":
            identity = request["material_id"]
        elif ref["kind"] == "activity" and source.get("kind") == "material":
            identity = source["id"]
        else:
            continue
        adoption = (ref.get("value") or {}).get("adoption") or {}
        digest = request.get("adoption_digest") or adoption.get("digest") or next((
            (item.get("adoption") or {}).get("digest")
            for item in snapshot.get("materials", []) if item["id"] == identity
        ), None)
        if digest:
            yield {
                "tool": "measurement.read",
                "arguments": {"material_id": identity, "adoption_digest": digest},
            }


def previous_subject(task, parent, *, session):
    """For an unqualified reply, carry addresses from the same discussion, never bodies."""
    if (
        not parent
        or parent.research_id != task.research_id
        or parent.payload.get("owner") != task.payload.get("owner")
        or parent.payload.get("withdrawn")
        or parent.payload.get("withdrawn_from_generation")
    ):
        return None
    turn = task.payload.get("parent_turn")
    generation = turn["generation"] if turn else parent.generation
    if generation != parent.generation:
        from grammosaic.storage.workspace import EventRow

        # Session state and passive canvas readings belong to the latest attempt.
        # Only explicit attachments survive on the immutable earlier user event.
        if not (question := turn.get("question_event_id")):
            return None
        inquiry = turn.get("inquiry_id")
        original = session.get(EventRow, question)
        refs = evidence_references(original.payload["data"].get("references", []))
        snapshot = {}
    else:
        inquiry = ((parent.payload.get("result") or {}).get("direction") or {}).get("id")
        # A question switch ends implicit inheritance for both attachments and the
        # earlier canvas. An explicit new reference can still address either one.
        if inquiry and parent.payload.get("inquiry_id") not in (None, inquiry):
            return None
        refs = evidence_references(parent.payload.get("references") or [])
        question = parent.payload.get("user_message_event_id") if refs else None
        snapshot = parent.payload.get("input") or {}
        if not refs and (page := (parent.payload.get("request") or {}).get("viewing")):
            refs = [page]
    if task.payload.get("inquiry_id") != (inquiry or parent.payload.get("inquiry_id")):
        return None
    # Script reuse follows the delivered file, not an arbitrary recent run.
    # Keep the original question's attachments and exact selections independent.
    scripts = []
    if generation == parent.generation:
        from grammosaic.research.delivery import cited_script_runs

        scripts = [
            {"tool": "code.read", "arguments": {"run_id": run}}
            for run in cited_script_runs(
                session, parent.research_id, parent.payload.get("result") or {},
            )
        ]
        if not refs:
            prior = (parent.payload.get("session_context") or {}).get("previous_subject")
            if not scripts:
                return prior
            if prior:
                attachments = [r for r in prior.get("readers", []) if r["tool"] != "code.read"]
                return {**prior, "readers": [*attachments, *scripts]}
    targets, records = discussion_targets(refs)
    sheets = [
        {"file_id": req["file_id"], "sheet": req["sheet"]}
        for ref in refs
        if ref["kind"] == "upload" and (req := ref.get("request", ref)).get("sheet")
    ]
    readers = scripts
    for reader in _prior_product_readers(refs, targets, snapshot, question):
        if reader not in readers:
            readers.append(reader)
    if not targets and not records and not readers:
        return None
    return {
        "task_id": parent.id,
        "generation": generation,
        "targets": [t.model_dump(mode="json", exclude_none=True) for t in targets],
        "record_ids": sorted(records),
        **({"sheets": sheets} if sheets else {}),
        **({"readers": readers} if readers else {}),
    }


def prior_readers(subject):
    """Open each product with its own reader and each original at its saved position."""
    readers = list(subject.get("readers", []))
    for index, target in enumerate(subject["targets"]):
        kind, identity = target["kind"], target["id"]
        if kind in {"material", "visualization", "reduction"}:
            continue
        if kind == "analysis":
            readers.append({"tool": "workspace.activity.source", "arguments": {
                "kind": kind, "id": identity,
            }})
        elif kind == "report":
            readers.append({"tool": "workspace.report.read", "arguments": {
                "report_id": identity, "reading": "body",
            }})
        elif kind != "upload" or target.get("row_indices"):
            reader = original_reader(target)
            if location := subject.get("_table_refs", {}).get(str(index)):
                args = reader["arguments"]
                if reader["tool"] == "code.artifact" and target.get("row_indices"):
                    reader["records"] = len(target["row_indices"])
                    args["row_indices"] = {"selection_ref": location + "/row_indices"}
                else:
                    reader = {"tool": "workspace.read", "arguments": {
                        "part": "evidence", "target": {"selection_ref": location},
                    }}
            readers.append(reader)
        else:
            sheets = [s for s in subject.get("sheets", []) if s["file_id"] == identity]
            for args in sheets or [{"file_id": identity}]:
                reader = {"tool": "research.files", "arguments": args}
                if reader not in readers:
                    readers.append(reader)
    return readers


def operation_targets(operations):
    """Follow addressed objects, never every object listed in a tool's result."""
    for operation in operations:
        receipt = operation.get("result") or {}
        if receipt.get("status") != "ok":
            continue
        args = operation.get("arguments") or {}
        if receipt.get("tool") == "research.files":
            from grammosaic.research.table_locations import upload_table

            value = (receipt.get("data") or {}).get("value") or {}
            if (isinstance(value, dict) and value.get("lookup")
                    and (item := value.get("file")) and item.get("id") == args.get("file_id")
                    and item.get("sha256") and (rows := upload_table(value).get("row_indices"))):
                yield RecordTarget(
                    kind="upload", id=item["id"], version=item["sha256"], row_indices=rows,
                )
            continue
        if receipt.get("tool") == "workspace.read" and args.get("part") == "evidence":
            trace = (receipt.get("data") or {}).get("evidence") or {}
            target = trace.get("target") or args["target"]
            if target.get("kind") != "question_use":
                yield RecordTarget.model_validate(target)
            continue
        if receipt.get("tool") == "measurement.read" and args.get("adoption_digest"):
            # A frozen adoption can differ from the current working material.
            continue
        for kind, key in (
            ("analysis", "analysis_id"),
            ("material", "material_id"),
            ("visualization", "visualization_id"),
        ):
            if isinstance(args.get(key), str) and args[key]:
                yield RecordTarget(kind=kind, id=args[key])
        if isinstance(args.get("run_id"), str) and args["run_id"]:
            # File names on other operations may identify inputs or scripts.
            if receipt.get("tool") == "code.artifact":
                yield RecordTarget(
                    kind="code",
                    id=args["run_id"],
                    artifact_name=args["name"],
                    **{
                        key: args[key]
                        for key in ("row_indices", "selection_ids", "pointer")
                        if args.get(key)
                    },
                )
            else:
                yield RecordTarget(kind="code", id=args["run_id"])
        query = args.get("query")
        if isinstance(query, dict):
            for key in ("variables", "sample_variables"):
                if isinstance(values := query.get(key), list):
                    for value in values:
                        if isinstance(value, str) and value:
                            yield RecordTarget(kind="material", id=value)


@dataclass
class DiscussionScope:
    """One decision's exact parts, related object identities and named judgments."""

    targets: list[RecordTarget]
    record_ids: set[str]
    identities: set[str]
    use_question_analyses: bool

    @classmethod
    def resolve(cls, frame, research, *, references=None, operations=()):
        from grammosaic.assistant.tasks.followup import object_ids

        refs = frame.get("references") if references is None else references
        page = (frame.get("current_request") or {}).get("screen_focus_at_send")
        selected = refs or ([page] if page else [])
        targets, records = discussion_targets(
            selected,
            object_readings=frame.get("object_readings", []),
            requested_reads=frame.get("requested_reads", []),
        )
        ids = object_ids(frame)
        if not selected and not ids and (prior := frame.get("previous_subject")):
            targets.extend(RecordTarget.model_validate(t) for t in prior["targets"])
            records.update(prior["record_ids"])
        mandate = frame.get("delegation") or {}
        targets.extend(RecordTarget.model_validate(t) for t in mandate.get("targets", []))
        for run in frame.get("completed_code_runs", []):
            if run.get("run_id"):
                targets.append(RecordTarget(kind="code", id=run["run_id"]))
        # A supporting lookup must not displace the question being answered.
        use_question_analyses = not (targets or records or ids)
        targets.extend(operation_targets(operations))
        # A run and a saved visualization have one registered owner. A
        # reusable sample may serve several analyses and implies no owner.
        runs = {t.id for t in targets if t.kind == "code"}
        charts = {t.id for t in targets if t.kind == "visualization"}
        for analysis in research.get("analyses") or []:
            if runs.intersection(analysis.get("code_run_ids", ())) or charts.intersection(
                analysis.get("visualization_ids", ())
            ):
                targets.append(RecordTarget(kind="analysis", id=analysis["id"]))
        unique = {t.model_dump_json(): t for t in targets}
        ids.update(t.id for t in targets)
        return cls(list(unique.values()), records, ids, use_question_analyses)

    def include_question(self, inquiry):
        """Explicit objects narrow a discussion. Otherwise use the question's own analyses."""
        if not inquiry.get("focus"):
            return
        if self.use_question_analyses:
            for target in question_targets(inquiry):
                if target not in self.targets:
                    self.targets.append(target)
                    self.identities.add(target.id)
        self.record_ids.update(item["id"] for item in inquiry.get("findings", []))

    def locate_inputs(self, inquiry, entries, reads, selected_records):
        """Offer declared input readers, without treating a mount as row-level evidence."""
        addresses = list(self.targets)
        citations = self.record_ids if self.use_question_analyses else selected_records
        if citations:
            for entry in entries:
                if entry.id in citations:
                    addresses.extend(entry.evidence_objects)
        include_sources(inquiry, addresses, reads)

    def encoded(self, handles):
        """Resolve membership on saved IDs, then use the thread's aliases for projection."""
        if not any(t.kind == "common_sample" or t.source_record for t in self.targets):
            return self
        targets = [
            RecordTarget.model_validate(handles.encode(t.model_dump(mode="json")))
            for t in self.targets
        ]
        return DiscussionScope(
            targets,
            self.record_ids,
            self.identities | {t.id for t in targets},
            self.use_question_analyses,
        )
