"""Resolve the reading subject once, independently of thread history and write authority."""

from dataclasses import dataclass

from grammosaic.app.research.discussion_contracts import evidence_references
from grammosaic.assistant.tasks.memory import discussion_targets
from grammosaic.research.cited_objects import original_reader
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


def inquiry_readers(inquiry):
    """Present the question's adopted basis and tables as directly callable readers."""
    view = dict(inquiry)
    if focus := inquiry.get("focus"):
        view["read"] = {
            "tool": "workspace.read",
            "arguments": {"part": "judgments", "question_id": focus},
        }
    if "adopted" in inquiry:
        adopted = dict(inquiry["adopted"])
        if basis := adopted.pop("basis", None):
            adopted["basis_read"] = original_reader(basis)
        view["adopted"] = adopted
    if "analyses" in inquiry:
        version = next(
            (q["version"] for q in inquiry.get("questions", []) if q["id"] == focus), None
        )
        view["analyses"] = [
            analysis_use(item, focus, version, index)
            for index, item in enumerate(inquiry["analyses"])
        ]
    if "evidence_uses" in inquiry:
        view["evidence_uses"] = [
            {**{k: v for k, v in use.items() if k != "target"},
             "read": original_reader(use["target"])}
            for use in inquiry["evidence_uses"]
        ]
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


def previous_subject(task, parent, *, session):
    """For an unqualified reply, carry addresses from the same discussion, never bodies."""
    if (
        not parent
        or parent.research_id != task.research_id
        or parent.payload.get("owner") != task.payload.get("owner")
        or parent.payload.get("withdrawn")
        or parent.payload.get("withdrawn_from_generation")
        or parent.payload.get("worker")
    ):
        return None
    turn = task.payload.get("parent_turn")
    generation = turn["generation"] if turn else parent.generation
    if generation != parent.generation:
        from grammosaic.app.storage import EventRow

        # Session state and passive canvas readings belong to the latest attempt.
        # Only explicit attachments survive on the immutable earlier user event.
        if not (question := turn.get("question_event_id")):
            return None
        inquiry = turn.get("inquiry_id")
        original = session.get(EventRow, question)
        refs = evidence_references(original.payload["data"].get("references", []))
    else:
        inquiry = ((parent.payload.get("result") or {}).get("direction") or {}).get("id")
        refs = evidence_references(parent.payload.get("references") or [])
        if not refs and (page := (parent.payload.get("request") or {}).get("viewing")):
            refs = [page]
    if task.payload.get("inquiry_id") != (inquiry or parent.payload.get("inquiry_id")):
        return None
    if not refs and generation == parent.generation:
        return (parent.payload.get("session_context") or {}).get("previous_subject")
    targets, records = discussion_targets(refs)
    if not targets and not records:
        return None
    return {
        "task_id": parent.id,
        "generation": generation,
        "targets": [t.model_dump(mode="json", exclude_none=True) for t in targets],
        "record_ids": sorted(records),
    }


def operation_targets(operations):
    """Follow addressed objects, never every object listed in a tool's result."""
    for operation in operations:
        receipt = operation.get("result") or {}
        if receipt.get("status") != "ok":
            continue
        args = operation.get("arguments") or {}
        if receipt.get("tool") == "workspace.read" and args.get("part") == "evidence":
            trace = (receipt.get("data") or {}).get("evidence") or {}
            target = trace.get("target") or args["target"]
            if target.get("kind") != "question_use":
                yield RecordTarget.model_validate(target)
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
        trial = research.get("trial")
        if trial and any(
            ref["kind"] == "trial"
            and (draft := ref.get("request", ref).get("draft"))
            and all(trial.get(k) == v for k, v in draft.items())
            for ref in selected
        ):
            targets.append(RecordTarget(kind="trial", id=trial["id"]))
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
            for use in inquiry.get("analyses", []):
                if use["analysis_id"] not in self.identities:
                    self.targets.append(RecordTarget(kind="analysis", id=use["analysis_id"]))
                    self.identities.add(use["analysis_id"])
            for use in inquiry.get("evidence_uses", []):
                target = RecordTarget.model_validate(use["target"])
                if target not in self.targets:
                    self.targets.append(target)
                    self.identities.add(target.id)
        self.record_ids.update(item["id"] for item in inquiry.get("findings", []))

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
