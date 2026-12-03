"""Shared research judgments, guidance and reasons over the existing saved authorities.

Memory, graph and figure readers consume these records. Numerical artifacts and user
messages remain the original sources; no graph database or second summary is stored.
"""

import hashlib
import json
import re
from typing import Literal
from uuid import uuid4

from pydantic import Field, model_validator
from sqlalchemy import JSON, func, select, text, tuple_

from grammosaic.app.storage import (
    PATH_ARTIFACT_FIELDS,
    PATH_ARTIFACT_FILTER_SQL,
    PATH_ARTIFACT_INDEX,
    PATH_ARTIFACT_PROJECTION_SQL,
    ArtifactRow,
    CodeRunRow,
    MemoryRow,
    PreparationRow,
    ReceiptRecord,
    ReductionRow,
    RelationshipJobRow,
    RelationshipResultRow,
    ReportRow,
    TaskRow,
    VisualizationRow,
)
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.research.key_comparisons import KeyComparison, read_key_comparisons
from grammosaic.research.memory_contracts import (
    ClosureReview,
    JudgmentCheck,
    JudgmentKind,
    JudgmentReview,
    MaterialDependency,
    MemoryEntry,
    NonBlankText,
    ScientificConcern,
    record_reading,
)
from grammosaic.research.objects import ChoiceOrigin, Operation, RecordTarget
from grammosaic.research.quantity_readings import cited_quantities

_PRESERVED_SCIENTIFIC_FIELDS = (
    "judgment_kind",
    "research_question",
    "reconsider_when",
    "qualification",
    "evidence_scope",
    "limitations",
    "challenges_record_ids",
    "material_dependencies",
)


class SaveResearchRecord(Operation):
    record_type: Literal["finding", "reason"]
    judgment_kind: JudgmentKind | None = Field(
        default=None,
        description="For findings: hypothesis is tentative and may lack evidence; "
        "observation reports what was observed; interpretation explains its meaning. "
        "Classification does not certify scientific support. Omission on correction "
        "retains the original classification; explicit null clears it.",
    )
    research_question: NonBlankText | None = Field(
        default=None,
        description="The research question this judgment or reason addresses. Use "
        "related_record_ids to link existing judgments and concerns, and qualification "
        "for scope beyond the essential caveat already in summary. Omission on "
        "correction retains the original question; explicit null clears it.",
    )
    title: str = Field(min_length=1)
    summary: str = Field(
        min_length=1, description="Readable finding/reason with its essential caveat"
    )
    content: str = Field(
        min_length=1, description="Full explanation; do not copy entire tool output"
    )
    basis: Literal["source", "program_fact", "researcher_decision", "inference", "unknown"]
    evidence_scope: NonBlankText | None = Field(
        default=None,
        description="What population, material version or comparison the cited evidence directly "
        "covers, when relevant to interpreting the finding.",
    )
    key_comparisons: list[KeyComparison] | None = Field(
        default=None,
        description="Optional central proportions or contrasts in a finding, computed from exact "
        "saved CSV records. On correction, null retains comparisons if evidence and targets are unchanged. "
        "Rebind changed numerical claims; [] clears this field.",
    )
    qualification: str = Field(
        default="",
        description="Additional scope caveat. Omission on correction retains it; "
        "empty text clears it.",
    )
    limitations: list[str] = Field(
        default_factory=list,
        description="Scientific limitations. Omission on correction retains them; "
        "empty list clears them.",
    )
    evidence_refs: list[str] = Field(default_factory=list)
    targets: list[RecordTarget] = Field(
        default_factory=list,
        description="Exact existing research objects this judgment is about; not the next work.",
    )
    related_record_ids: list[str] = Field(
        default_factory=list,
        description="Existing research record IDs this judgment explicitly depends on, "
        "such as a current finding or expert correction; not raw evidence references. "
        "Use supersedes alone for the historical record being corrected. "
        "Corrections must explicitly select their current supporting records.",
    )
    material_dependencies: list[MaterialDependency] | None = Field(
        default_factory=list,
        description="Exact research-local adopted content used by this judgment, relevant "
        "aspects and scientific role. On correction use null to retain original adoptions, "
        "including their exact digests. Supply [] to clear or a list to replace.",
    )
    challenges_record_ids: list[NonBlankText] = Field(
        default_factory=list,
        description="Exact existing records challenged by this evidence or opinion; "
        "distinct from supporting dependencies. An objection does not falsify its target "
        "or automatically falsify a replacement. Unresolved objections remain discoverable "
        "along correction history until explicitly checked. Omission on correction retains "
        "the challenge targets; explicit [] clears them.",
    )
    reconsider_when: NonBlankText | None = Field(
        default=None,
        description="New evidence, expert guidance or changed conditions that warrant "
        "reconsidering this judgment. Omission on correction retains it; null clears it.",
    )
    motivates: list[RecordTarget] = Field(
        default_factory=list,
        description="Exact existing work actually prompted by this finding/reason. "
        "Leave empty for merely proposed or unlinked future work; never infer a link from time.",
    )
    supersedes: str | None = Field(
        default=None,
        description="Historical record replaced by this correction/retirement; "
        "this is not a supporting dependency.",
    )
    action: Literal["note", "correct", "retire"] = Field(
        default="note",
        description="A note keeps existing judgments current. To replace or withdraw a judgment, "
        "use correct or retire with its record ID in supersedes.",
    )
    concern: ScientificConcern | None = Field(
        default=None,
        description="Optional scientific concern and its actual disposition; "
        "unavailable is not addressed.",
    )
    closure_review: ClosureReview | None = Field(
        default=None,
        description="Optional assessment of the current answer and reason for stopping. "
        "Link existing supporting findings and concerns through related_record_ids; "
        "preserve their actual evidence and input/result identities. This summarizes "
        "delivery scope and stopping, not a replacement for those findings. Correct or "
        "retire changed findings with supersedes before linking their current versions.",
    )

    judgment_review: JudgmentReview | None = Field(
        default=None,
        description="Explicit check of one exact judgment against exact changes or objections. "
        "Use evidence_refs and related_record_ids for actual supporting evidence. "
        "retain/coexist/pending are reason notes; revise/withdraw replace the reviewed finding.",
    )

    @model_validator(mode="after")
    def replacement(self):
        if self.key_comparisons and (self.record_type != "finding" or self.action == "retire"):
            raise ValueError("Key comparisons belong to live findings")
        if self.judgment_kind is not None and self.record_type != "finding":
            raise ValueError("judgment_kind classifies findings only")
        if (self.action != "note") != (self.supersedes is not None):
            raise ValueError("Correction/retirement must name the original record")
        if not all(value.strip() for value in (self.title, self.summary, self.content)):
            raise ValueError("Research records need a readable title, summary and explanation")
        if any(
            t.kind not in {"code", "visualization", "result", "job", "report"}
            for t in self.motivates
        ):
            raise ValueError(
                "motivates names actual saved work; keep an unexecuted idea in content "
                "and use targets for its plan or analysis context"
            )
        if set(self.related_record_ids) & set(self.challenges_record_ids):
            raise ValueError("A record cannot be both supporting and challenged")
        if self.supersedes in self.challenges_record_ids:
            raise ValueError("Use supersedes alone for the historical record being corrected")
        review = self.judgment_review
        if review:
            expected_action = {"revise": "correct", "withdraw": "retire"}.get(
                review.outcome, "note"
            )
            if self.action != expected_action and not (
                expected_action == "note" and self.action == "correct"
            ):
                raise ValueError("Review outcome and correction action must agree")
            if expected_action != "note":
                if self.supersedes != review.reviewed_record_id or self.record_type != "finding":
                    raise ValueError(
                        "Revision/withdrawal must supersede the exact reviewed finding"
                    )
            elif self.record_type != "reason":
                raise ValueError("Unchanged or pending judgment checks are reason notes")
            if (review.outcome == "coexist") != (review.resulting_record_id is not None):
                raise ValueError("Only coexist names an existing resulting finding")
            if review.reviewed_record_id in review.trigger_record_ids:
                raise ValueError("The reviewed judgment is distinct from its triggering changes")
        return self


def revision(session, research_id):
    return (
        session.scalar(
            select(func.max(MemoryRow.revision)).where(MemoryRow.research_id == research_id)
        )
        or 0
    )


def touch(session, research, task=None):
    from grammosaic.research.workspace import now

    research.updated_at = now()
    if task is not None:
        task.payload = {**task.payload, "updated_at": research.updated_at}


def _artifact_directory(session, research_id, references):
    """Project task-local aliases and exact cross-turn saved evidence."""
    if not references:
        return {}
    p = ArtifactRow.payload
    paths = (
        "research_id",
        "tool",
        "status",
        "data.binding",
        "data.value.id",
        "data.value.run_id",
        "data.value.name",
        "data.value.research_id",
        "data.value.plan.id",
        "data.value.plan.revision",
        "data.value.plan.specification.version",
        "data.value.job.id",
        "data.value.job.input_id",
        "data.value.input_binding",
    )
    query = (
        select(
            ArtifactRow.task_id,
            ArtifactRow.ref,
            func.json_extract(p, *("$." + path for path in paths), type_=JSON),
        )
        .join(TaskRow)
        .where(TaskRow.research_id == research_id)
    )
    values = {
        (tid, ref): projected
        for tid, ref, projected in session.execute(
            query.where(tuple_(ArtifactRow.task_id, ArtifactRow.ref).in_(references))
        )
    }
    missing = {}
    for tid, ref in references - values.keys():
        # Only content-addressed results have a stable meaning outside their original task.
        if re.fullmatch(r"result:[0-9a-f]{64}", ref):
            missing.setdefault(ref, []).append(tid)
    if missing:
        for _, ref, projected in session.execute(
            query.where(
                ArtifactRow.ref.in_(missing), p["result_ref"].as_string() == ArtifactRow.ref
            ).order_by(TaskRow.id)
        ):
            for tid in missing.pop(ref, []):
                values[tid, ref] = projected
    by_task = {}
    for (tid, ref), projected in values.items():
        (
            owner_research,
            tool,
            status,
            binding,
            identity,
            run,
            name,
            rid,
            pid,
            rev,
            version,
            jid,
            iid,
            ib,
        ) = projected
        if owner_research is not None and owner_research != research_id:
            continue
        value = {
            "id": identity,
            "run_id": run,
            "name": name,
            "research_id": rid,
        }
        if pid is not None:
            value["plan"] = {"id": pid, "revision": rev, "specification": {"version": version}}
            if jid is not None:
                value["job"] = {"id": jid, "input_id": iid}
            if ib is not None:
                value["input_binding"] = ib
        by_task.setdefault(tid, {})[ref] = {
            "tool": tool,
            "status": status,
            "data": {"value": value, "binding": binding},
        }
    return by_task


def _target_references(session, research_id, references):
    """Classify just the requested receipts; the event log is not their authority."""
    if not references:
        return references
    known_noncode = session.execute(
        select(ArtifactRow.task_id, ArtifactRow.ref).join(TaskRow).where(
            TaskRow.research_id == research_id,
            tuple_(ArtifactRow.task_id, ArtifactRow.ref).in_(references),
            ArtifactRow.payload["tool"].as_string().not_in(("code.read", "code.execute", "code.artifact")),
        )
    )
    # An absent task-local alias can still resolve to a saved content-addressed
    # receipt in this study. The ordinary artifact directory checks that identity.
    return references.difference(known_noncode)


def _targets(entry, artifacts, references=()):
    """Use exact read identities and the saved discussion target, never live UI selection."""
    targets = list(entry.targets)
    for binding in entry.bindings:
        if binding.analysis_result:
            targets.append(RecordTarget(kind="result", id=binding.analysis_result))
        elif binding.analysis_input_job:
            targets.append(RecordTarget(kind="job", id=binding.analysis_input_job))
    for ref in entry.evidence_refs:
        artifact = artifacts.get(ref.partition("#")[0], {})
        if artifact.get("status") != "ok":
            continue
        value = artifact.get("data", {}).get("value", {})
        tool = artifact.get("tool")
        if tool in {"code.execute", "code.read"} and value.get("id"):
            matches = [
                item.get("request", {})
                for item in references
                if item.get("request", {}).get("kind") == "code"
                and item["request"].get("run_id") == value["id"]
                and item["request"].get("artifact_name")
            ]
            targets.extend(
                RecordTarget(kind="code", id=value["id"], artifact_name=item["artifact_name"])
                for item in matches
            ) if matches else targets.append(RecordTarget(kind="code", id=value["id"]))
        elif tool == "code.artifact" and value.get("run_id"):
            targets.append(
                RecordTarget(kind="code", id=value["run_id"], artifact_name=value["name"])
            )
    return list({t.model_dump_json(): t for t in targets}.values())


def _receipt_sql(sql, alias):
    return sql.replace("json_extract(payload,", f"json_extract({alias}.payload,")


_SAVED_RECEIPT_PROJECTION = _receipt_sql(PATH_ARTIFACT_PROJECTION_SQL, "saved")
_ORIGINAL_RECEIPT_PROJECTION = _receipt_sql(PATH_ARTIFACT_PROJECTION_SQL, "original")
_RECEIPT_FIELDS = tuple(PATH_ARTIFACT_FIELDS)
_RECEIPT_TOOL = _RECEIPT_FIELDS.index("tool")
_RECEIPT_REF = _RECEIPT_FIELDS.index("result_ref")
_SAVED_OBJECT_IDS = ", ".join(
    f"json_extract({_SAVED_RECEIPT_PROJECTION}, '$[{_RECEIPT_FIELDS.index(field)}]')"
    for field in ("result_id", "binding_result", "code_id", "code_run_id")
)
_CONTENT_RECEIPT = re.compile(r"result:[0-9a-f]{64}")

# Drive exact aliases through the requested rows and reuse the compact path index.
# Noncandidate receipts never need their scientific bodies inspected.
_EVIDENCE_RECEIPTS = text(f"""
    WITH requested AS (
        SELECT key AS number, value->>0 AS task_id, value->>1 AS ref,
               value->>2 AS exact, value->>3 AS path
        FROM json_each(:addresses)
    )
    SELECT requested.number, saved.task_id, saved.ref,
           {_SAVED_RECEIPT_PROJECTION} AS projection,
           CASE WHEN json_extract({_SAVED_RECEIPT_PROJECTION}, '$[{_RECEIPT_TOOL}]')
                     IN ('code.read', 'code.execute', 'code.artifact')
                THEN json_extract(
                    saved.payload, '$.input.name', '$.data.value.name', '$.data.value.status',
                    '$.data.value.research_id'
                )
           END AS code_details,
           json_type(saved.payload, requested.path) AS location_type,
           json_type(saved.payload, '$.data.value') AS value_type
    FROM requested
    CROSS JOIN workspace_tasks source
        ON source.id = requested.task_id AND source.research_id = :research_id
    CROSS JOIN workspace_task_artifacts saved INDEXED BY {PATH_ARTIFACT_INDEX.name}
        ON saved.ref = requested.ref
        AND saved.task_id = coalesce(
            (SELECT local.task_id FROM workspace_task_artifacts local
             WHERE local.task_id = source.id AND local.ref = requested.ref),
            (SELECT owned.id FROM workspace_tasks owned
             CROSS JOIN workspace_task_artifacts original INDEXED BY {PATH_ARTIFACT_INDEX.name}
             WHERE requested.exact AND owned.research_id = :research_id
               AND original.task_id = owned.id AND original.ref = requested.ref
               AND {_receipt_sql(PATH_ARTIFACT_FILTER_SQL, "original")}
               AND json_extract({_ORIGINAL_RECEIPT_PROJECTION}, '$[{_RECEIPT_REF}]') = original.ref
             ORDER BY owned.id LIMIT 1)
        )
    WHERE {_receipt_sql(PATH_ARTIFACT_FILTER_SQL, "saved")}
      AND json_extract({_SAVED_RECEIPT_PROJECTION}, '$[{_RECEIPT_TOOL}]') IN (
          'analysis.result', 'code.read', 'code.execute', 'code.artifact', 'evidence.result'
      )
      AND (:object_ids IS NULL
          OR json_extract({_SAVED_RECEIPT_PROJECTION}, '$[{_RECEIPT_TOOL}]') = 'evidence.result'
          OR EXISTS (SELECT 1 FROM json_each(:object_ids) AS object_id
                     WHERE object_id.value IN ({_SAVED_OBJECT_IDS})))
""").columns(projection=JSON, code_details=JSON)

_OWNED_EVIDENCE_OBJECTS = text("""
    WITH requested AS (
        SELECT key AS number, value->>0 AS kind, value->>1 AS id, value->>2 AS artifact
        FROM json_each(:objects)
    )
    SELECT requested.number FROM requested
    JOIN workspace_relationship_results result ON result.id = requested.id
    JOIN workspace_relationship_jobs job ON job.id = result.run_id
    WHERE requested.kind = 'result' AND job.kind = 'run' AND job.research_id = :research_id
    UNION ALL
    SELECT requested.number FROM requested
    JOIN workspace_code_runs run ON run.id = requested.id
    WHERE requested.kind = 'code' AND run.research_id = :research_id
      AND (requested.artifact IS NULL OR EXISTS (
          SELECT 1 FROM json_each(run.payload, '$.artifacts') artifact
          WHERE CASE WHEN artifact.type = 'object' THEN artifact.value->>'$.name' END
              = requested.artifact
      ))
""")


def _receipt_pointer(pointer):
    """Translate a stored JSON pointer without reading the cited value."""
    if not pointer:
        return ()
    if not pointer.startswith("/") or re.search(r"~(?![01])", pointer):
        return None
    return tuple(part.replace("~1", "/").replace("~0", "~") for part in pointer[1:].split("/"))


def _receipt_json_path(parts):
    return "$" + "".join(
        f"[{part}]" if re.fullmatch(r"0|[1-9][0-9]*", part)
        else "." + json.dumps(part, ensure_ascii=False)
        for part in parts
    )


def _read_evidence_receipts(session, research_id, addresses, *, object_ids):
    """Read only specifically cited locations. A local alias takes precedence."""
    requested = []
    candidates = []
    for task_id, reference in addresses:
        ref, _, pointer = reference.partition("#")
        parts = _receipt_pointer(pointer)
        if ref and parts is not None and (not parts or parts[0] == "data"):
            requested.append((task_id, reference))
            candidates.append((
                task_id, ref, bool(_CONTENT_RECEIPT.fullmatch(ref)),
                _receipt_json_path(parts),
            ))
    if not candidates:
        return {}
    return {
        requested[row.number]: row
        for row in session.execute(
            _EVIDENCE_RECEIPTS,
            {
                "addresses": json.dumps(candidates), "research_id": research_id,
                "object_ids": None if object_ids is None else json.dumps(sorted(object_ids)),
            },
        )
    }


_RESULT_METADATA = frozenset({
    "input", "id", "result_id", "content_result_id", "run_id", "research_id",
    "created_at", "status", "version", "read_only", "new_calculation",
    "authorization_record_matches_input", "quantity_semantics", "changes_relationship_model",
})


def _cited_evidence_object(row, identity, pointer, research_id):
    """Select object identities from the actual successful reader output."""
    if row.value_type != "object":
        return None
    tool = identity["tool"]
    if tool == "analysis.result":
        if not (
            pointer in ((), ("data",), ("data", "value"))
            or pointer[:2] == ("data", "findings")
            or pointer[:2] == ("data", "value") and pointer[2] not in _RESULT_METADATA
        ):
            return None
        result_arg, result_binding = identity["result_id"], identity["binding_result"]
        if result_arg and result_binding and result_arg != result_binding:
            return None
        return ("result", result_binding or result_arg, None)
    if tool in {"code.read", "code.execute", "code.artifact"}:
        name_arg, name, code_status, value_research = row.code_details
        if value_research not in (None, research_id):
            return None
        if pointer not in ((), ("data",), ("data", "value")) and (
            pointer[:2] != ("data", "value")
            or pointer[2] in {"id", "run_id", "name", "research_id", "media_type"}
        ):
            return None
        if tool == "code.artifact":
            if not isinstance(name, str) or not name or (name_arg and name_arg != name):
                return None
            run_id = identity["code_run_id"]
        else:
            if tool == "code.execute" and code_status not in (None, "succeeded"):
                return None
            run_id, name = identity["code_id"], None
        if identity["run_id"] and identity["run_id"] != run_id:
            return None
        return ("code", run_id, name)
    return None


def project_evidence_objects(session, research_id, entries, *, object_ids=None, record_ids=None):
    """Locate cited output for exact reads or an explicitly focused object search."""
    for entry in entries:
        entry.evidence_objects = []
    if object_ids is not None and not object_ids:
        return
    by_id = {entry.id: entry for entry in entries}
    by_entry = {}
    for entry in entries:
        if not entry.source_task or (record_ids is not None and entry.id not in record_ids):
            continue
        previous = by_id.get(entry.supersedes)
        # Older corrections can copy references without preserving which turn's
        # alias they meant. Content-addressed references retain their identity.
        inherited_aliases = (
            set(previous.evidence_refs)
            if previous is not None and previous.source_task != entry.source_task else set()
        )
        by_entry[entry.id] = [
            (entry.source_task, ref) for ref in entry.evidence_refs
            if ref not in inherited_aliases or _CONTENT_RECEIPT.fullmatch(ref.partition("#")[0])
        ]
    citations = {citation for addresses in by_entry.values() for citation in addresses}
    if not citations:
        return
    pending = {citation: (citation, set(), None) for citation in sorted(citations)}
    receipts, objects = {}, {}
    while pending:
        requested = {address for address, _, _ in pending.values()} - receipts.keys()
        receipts.update(dict.fromkeys(requested))
        receipts.update(_read_evidence_receipts(
            session, research_id, sorted(requested), object_ids=object_ids
        ))
        following = {}
        for citation, (address, seen, expected_type) in pending.items():
            row = receipts.get(address)
            if row is None or row.location_type is None or (
                expected_type is not None and expected_type != row.location_type
            ):
                continue
            identity = dict(zip(PATH_ARTIFACT_FIELDS, row.projection, strict=True))
            if identity["research_id"] not in (None, research_id):
                continue
            pointer = address[1].partition("#")[2]
            if identity["tool"] == "evidence.result":
                original_ref = identity["evidence_ref"]
                if row.value_type is None or not isinstance(original_ref, str) or not original_ref:
                    continue
                if pointer not in {"", "/data", "/data/value"} and not pointer.startswith(
                    "/data/value/"
                ):
                    continue
                original_root, _, original_pointer = original_ref.partition("#")
                suffix = original_pointer
                if pointer.startswith("/data/value/"):
                    suffix += pointer.removeprefix("/data/value")
                resolved = row.task_id, original_root + ("#" + suffix if suffix else "")
                key = row.task_id, row.ref
                if key not in seen:
                    selected_type = (
                        row.location_type if pointer.startswith("/data/value/") else row.value_type
                    )
                    following[citation] = resolved, seen | {key}, selected_type
            else:
                target = _cited_evidence_object(
                    row, identity, _receipt_pointer(pointer), research_id
                )
                if target and isinstance(target[1], str) and target[1] and (
                    object_ids is None or target[1] in object_ids
                ):
                    objects[citation] = target
        pending = following
    if not objects:
        return
    candidates = list(dict.fromkeys(objects.values()))
    owned = {
        candidates[index] for index in session.scalars(
            _OWNED_EVIDENCE_OBJECTS,
            {"objects": json.dumps(candidates), "research_id": research_id},
        )
    }
    for entry in entries:
        cited = dict.fromkeys(objects.get(address) for address in by_entry.get(entry.id, []))
        entry.evidence_objects = [
            RecordTarget(kind=target[0], id=target[1], artifact_name=target[2])
            for target in cited if target in owned
        ]


def _scope_assessment(details, discussion_target, *, require_result_binding=False):
    """Check each actual source independently; different originals are not missing ones."""
    from grammosaic.assistant.tasks.interpretation_memory import (
        applicability,
        interpretation_validity,
    )

    validity, scopes = [], []
    for detail in details:
        kwargs = dict(
            missing_fields=detail["binding_fields_missing"],
            require_result_binding=require_result_binding,
        )
        validity.append(interpretation_validity(detail["binding"], **kwargs))
        scopes.append(applicability(detail["binding"], discussion_target, **kwargs))
    return {
        "status": "needs_review" if any(v[0] == "needs_review" for v in validity) else "active",
        "review_reasons": list(dict.fromkeys(v[1] for v in validity if v[1])),
        "applicability": (
            "unknown"
            if any(v[0] == "unknown" for v in scopes)
            else "other_scope"
            if any(v[0] == "other_scope" for v in scopes)
            else scopes[0][0]
        ),
        "applicability_note": "\n".join(dict.fromkeys(v[1] for v in scopes if v[1])) or None,
    }


def _task_records(task_id, payload, artifacts, discussion_target):
    from grammosaic.app.research.discussions import artifact_binding
    from grammosaic.assistant.tasks.interpretation_memory import (
        BINDING_FIELDS,
        claim_text,
        frozen_binding,
        interpretation_entries,
        interpretation_provenance,
        memory_binding,
        scope_text,
    )

    result = payload.get("result") or {}
    entries, origins = [], {}
    for i, claim in enumerate(result.get("claims", [])):
        scoped = bool(claim.get("analysis_fact_refs"))
        bindings = [
            artifact_binding(artifacts.get(ref.partition("#")[0]))
            for ref in dict.fromkeys(claim.get("analysis_fact_refs", []))
        ]
        details = []
        for value in bindings:
            value = value or {}
            detail = {
                "binding": frozen_binding(value),
                "binding_fields_missing": [f for f in BINDING_FIELDS if f not in value],
            }
            if detail not in details:
                details.append(detail)
        binding = details[0]["binding"] if details else frozen_binding({})
        missing = details[0]["binding_fields_missing"] if details else list(BINDING_FIELDS)
        assessment = _scope_assessment(details, discussion_target) if scoped else {}
        if claim.get("citation_status") == "unresolved":
            assessment["status"] = "needs_review"
            assessment["review_reasons"] = [
                *assessment.get("review_reasons", []),
                "The judgment contains unresolved evidence references.",
            ]
        identity = f"task:{task_id}:claim:{i}"
        if scoped:
            origins[identity] = {
                "entry_id": identity,
                "pointer": f"/result/claims/{i}",
                "binding": binding,
                "binding_fields_missing": missing,
                "bindings": details,
            }
        entries.append(
            MemoryEntry(
                id=identity,
                kind="suggestion",
                record_type="finding",
                text=claim_text(claim)
                + (
                    "\n"
                    + "\n".join(
                        scope_text(
                            d["binding"],
                            discussion_target,
                            missing_fields=d["binding_fields_missing"],
                        )
                        for d in details
                    )
                    if scoped
                    else ""
                ),
                content=claim["text"],
                summary=claim["text"],
                basis=claim["basis"],
                qualification=claim.get("qualification"),
                bindings=[memory_binding(d["binding"]) for d in details] if scoped else [],
                **assessment,
                source_task=task_id,
                evidence_refs=list(
                    dict.fromkeys(
                        [*claim.get("evidence_refs", []), *claim.get("analysis_fact_refs", [])]
                    )
                ),
            )
        )
    for origin in interpretation_provenance(task_id, payload, artifacts):
        origins[origin["entry_id"]] = origin
    entries.extend(interpretation_entries(task_id, payload, discussion_target, artifacts))
    from grammosaic.app.evidence.references import original_evidence_location

    for item in entries:
        for ref in item.evidence_refs:
            artifact = artifacts.get(ref.partition("#")[0])
            if artifact:
                original, location = original_evidence_location(artifact, artifacts.get, ref)
                if original and original.get("status") == "ok":
                    pointer = location.partition("#")[2]
                    item.quantity_readings.extend(cited_quantities(ref, original, pointer))
        item.record_type = "finding"
        item.origin = ChoiceOrigin(
            actor="assistant",
            task_id=task_id,
            message_event_id=payload.get("user_message_event_id"),
        )
        item.created_at = payload.get("created_at")
        item.targets = _targets(item, artifacts, payload.get("references", []))
    return entries, origins


def _guidance(research):
    for requirement in research.payload.get("requirements", []):
        previous = None
        for value in [*requirement.get("history", []), requirement]:
            identity = f"requirement:{requirement['id']}:{value['version']}"
            yield MemoryEntry(
                id=identity,
                kind="researcher_note",
                record_type="expert_guidance",
                title="专业指导",
                summary=value.get("withdrawal_reason") or value["text"],
                text=value.get("withdrawal_reason") or value["text"],
                content=value.get("withdrawal_reason") or value["text"],
                basis="researcher_decision",
                origin=value["origin"],
                recorder=value.get("recorder"),
                source_message=value.get("source_message"),
                source_message_event_id=value.get("source_message_event_id"),
                source_task=value["origin"].get("task_id"),
                supersedes=previous,
                status="superseded" if value is not requirement else "active",
                action="retire"
                if value.get("status") == "withdrawn"
                else "correct"
                if previous
                else "note",
                # Message references locate the source discussion; only explicit
                # targets define applicability. An empty target list is global.
                targets=[RecordTarget.model_validate(t) for t in value.get("targets", [])],
            )
            previous = identity


def _reasons(session, research_id):
    """Frozen method choices are actual recorded reasons, not inferred causal steps."""
    p = RelationshipJobRow.binding["plan"]
    grouped = {}
    for jid, pid, rev, reasons, created in session.execute(
        select(
            RelationshipJobRow.id,
            p["id"],
            p["revision"],
            p["workspace_plan"]["choice_reasons"],
            RelationshipJobRow.payload["created_at"],
        ).where(RelationshipJobRow.research_id == research_id)
    ):
        for reason in reasons or []:
            key = hashlib.sha256(
                json.dumps([pid, rev, reason], sort_keys=True, ensure_ascii=False).encode()
            ).hexdigest()
            identity = "reason:" + key
            if identity not in grouped:
                grouped[identity] = MemoryEntry(
                    id=identity,
                    kind="decision",
                    record_type="reason",
                    title="推进理由",
                    summary=reason["reason"],
                    text=reason["reason"],
                    content=reason["reason"],
                    evidence_refs=reason.get("evidence_refs", []),
                    origin=reason.get("origin"),
                    source_task=(reason.get("origin") or {}).get("task_id"),
                    created_at=created,
                )
            target = RecordTarget(kind="job", id=jid)
            grouped[identity].targets.append(target)
            grouped[identity].motivates.append(target)
    return list(grouped.values())


def apply_corrections(
    session, research_id, entries, *, interpretation_origins=None, discussion_target=None
):
    from grammosaic.assistant.tasks.interpretation_memory import scope_text

    origins = interpretation_origins if interpretation_origins is not None else {}
    version = 0
    for row in session.scalars(
        select(MemoryRow).where(MemoryRow.research_id == research_id).order_by(MemoryRow.revision)
    ):
        version = row.revision
        item = MemoryEntry.model_validate(row.payload)
        prior = next((e for e in entries if e.id == item.supersedes), None)
        same_evidence = prior is not None and (
            not item.evidence_refs or set(item.evidence_refs) == set(prior.evidence_refs)
        )
        if prior:
            for field in _PRESERVED_SCIENTIFIC_FIELDS:
                if field not in row.payload:
                    setattr(item, field, getattr(prior, field))
            if same_evidence and not item.quantity_readings:
                item.quantity_readings = prior.quantity_readings
            if same_evidence and not item.source_readings:
                item.source_readings = prior.source_readings
            if same_evidence and not item.bindings:
                item.bindings = prior.bindings
            if not item.basis:
                item.basis = prior.basis
            for field in ("targets", "motivates", "record_type", "title"):
                if not getattr(item, field):
                    setattr(item, field, getattr(prior, field))
            if item.source_task is None:
                item.source_task = prior.source_task
            if not item.evidence_refs:
                item.evidence_refs = prior.evidence_refs
            if (
                prior.status == "needs_review"
                and item.evidence_refs == prior.evidence_refs
                and prior.review_reasons
            ):
                item.status = "needs_review"
                item.review_reasons = list(
                    dict.fromkeys(
                        [
                            *item.review_reasons,
                            *prior.review_reasons,
                        ]
                    )
                )
            prior.status = "superseded"
            prior.superseded_by = item.id
        origin = origins.get(item.supersedes) if same_evidence else None
        if origin:
            origins[item.id] = origin
            details = origin.get("bindings") or [
                {
                    "binding": origin["binding"],
                    "binding_fields_missing": origin["binding_fields_missing"],
                }
            ]
            require_result = origin["pointer"].startswith("/result/result_interpretations/")
            assessment = _scope_assessment(
                details, discussion_target, require_result_binding=require_result
            )
            item.applicability = assessment["applicability"]
            item.applicability_note = assessment["applicability_note"]
            item.text += (
                "\nOriginal interpretation target: "
                + origin["entry_id"]
                + "\n"
                + "\n".join(
                    scope_text(
                        detail["binding"],
                        discussion_target,
                        missing_fields=detail["binding_fields_missing"],
                        require_result_binding=require_result,
                    )
                    for detail in details
                )
            )
            if item.status == "active" and assessment["status"] == "needs_review":
                item.status = "needs_review"
                item.review_reasons = list(
                    dict.fromkeys(
                        [
                            *item.review_reasons,
                            *assessment["review_reasons"],
                        ]
                    )
                )
        entries.append(item)
    return version


def read_records(session, research, *, discussion_target=None, extra_entries=()):
    entries = list(extra_entries)
    durable = [
        MemoryEntry.model_validate(payload)
        for payload in session.scalars(
            select(MemoryRow.payload)
            .where(MemoryRow.research_id == research.id)
            .order_by(MemoryRow.revision)
        )
    ]
    # An already addressed historical claim retains its own correction/relationship
    # identity. Only unreferenced repetitions can disappear from this projection.
    addressed_ids = {
        identity
        for item in durable
        for identity in [
            item.supersedes,
            *item.related_record_ids,
            *item.challenges_record_ids,
            *(
                [
                    item.judgment_review.reviewed_record_id,
                    *item.judgment_review.trigger_record_ids,
                    item.judgment_review.resulting_record_id,
                ]
                if item.judgment_review
                else []
            ),
        ]
        if identity
    }
    tasks = list(
        session.execute(
            select(
                TaskRow.id,
                TaskRow.payload["result"]["claims"],
                TaskRow.payload["result"]["result_interpretations"],
                TaskRow.payload["result"]["plan_reviews"],
                TaskRow.payload["created_at"],
                TaskRow.payload["user_message_event_id"],
                TaskRow.payload["references"],
            )
            .where(
                TaskRow.research_id == research.id,
                TaskRow.payload["worker"].as_string().is_(None),
            )
            .order_by(TaskRow.id)
        )
    )
    tasks = [
        (
            identity,
            {
                "claims": claims or [],
                "result_interpretations": interpretations or [],
                "plan_reviews": reviews or [],
            },
            created,
            message,
            refs,
        )
        for identity, claims, interpretations, reviews, created, message, refs in tasks
        if claims or interpretations or reviews
    ]
    # Detail identities are needed only for actual judgments, not every successful
    # read in the research. Large map/table/tool payloads stay out of this read path.
    # Task-local aliases take precedence. Cross-turn references to content-addressed
    # observations retain the original artifact without copying its saved body.
    judgment_tasks = {task_id for task_id, *_ in tasks}
    references, target_references = set(), set()
    for item in [*(entry for entry in entries if entry.record_type is not None), *durable]:
        if not item.source_task:
            continue
        item_refs = {(item.source_task, ref.partition("#")[0]) for ref in item.evidence_refs}
        # Deduplication compares the original basis of actual task judgments.
        # Other saved records already carry their bindings and explicit targets.
        if item.source_task in judgment_tasks:
            references.update(item_refs)
        elif not item.targets:
            target_references.update(item_refs)
    for task_id, result, _, _, _ in tasks:
        claims = list(result.get("claims", []))
        for section in ("result_interpretations", "plan_reviews"):
            for interpretation in result.get(section, []):
                references.add(
                    (
                        task_id,
                        interpretation[
                            "plan_ref" if section == "plan_reviews" else "result_ref"
                        ].partition("#")[0],
                    )
                )
                claims.extend(interpretation.get("claims", []))
        for claim in claims:
            references.update(
                (task_id, ref.partition("#")[0])
                for ref in [*claim.get("evidence_refs", []), *claim.get("analysis_fact_refs", [])]
            )
    references.update(_target_references(session, research.id, target_references))
    directory = _artifact_directory(session, research.id, references)
    origins = {}
    for tid, result, created, message, refs in tasks:
        values, provenance = _task_records(
            tid,
            {
                "result": result,
                "created_at": created,
                "user_message_event_id": message,
                "references": refs or [],
            },
            directory.get(tid, {}),
            discussion_target,
        )
        for entry in values:

            def original_basis(item, task_artifacts):
                refs, targets, bindings = set(), list(item.targets), list(item.bindings)
                for ref in item.evidence_refs:
                    root, _, pointer = ref.partition("#")
                    artifact = task_artifacts.get(root, {})
                    value = artifact.get("data", {}).get("value", {})
                    identity = value.get("id")
                    source = next((r for r in durable if r.id == identity), None)
                    if (
                        artifact.get("status") == "ok"
                        and source is not None
                        and artifact.get("tool") in {"research.record.save", "research.record.read"}
                        and pointer
                        in {
                            "",
                            "/data/value",
                            "/data/value/content",
                            "/data/value/text",
                            "/data/value/summary",
                        }
                    ):
                        refs.update(source.evidence_refs)
                        targets.extend(source.targets)
                        bindings.extend(source.bindings)
                    else:
                        refs.add(ref)
                return (
                    refs,
                    # A legacy task claim can name only its figure. If an identical
                    # durable finding already owns the claim, keep its finer mark binding.
                    {t.model_dump_json(exclude={"selection_ids"}) for t in targets},
                    {binding.model_dump_json() for binding in bindings},
                )

            if entry.id not in addressed_ids and any(
                old.record_type == "finding"
                and old.source_task == tid
                and old.content == entry.content
                and old.basis == entry.basis
                and (old.qualification or "") == (entry.qualification or "")
                and old.limitations == entry.limitations
                and original_basis(old, directory.get(tid, {}))
                == original_basis(entry, directory.get(tid, {}))
                for old in [*durable, *entries]
            ):
                continue
            entries.append(entry)
        origins.update(provenance)
    entries.extend(_guidance(research))
    entries.extend(_reasons(session, research.id))
    apply_corrections(
        session,
        research.id,
        entries,
        interpretation_origins=origins,
        discussion_target=discussion_target,
    )
    for item in entries:
        item.evidence_objects = []
        if (
            item.record_type is None
            and item not in extra_entries
            and item.kind in {"researcher_note", "evidence", "suggestion"}
            and item.content
        ):
            item.record_type = "expert_guidance" if item.kind == "researcher_note" else "finding"
        if item.record_type:
            item.title = (
                item.title
                or {"finding": "研究发现", "reason": "推进理由", "expert_guidance": "专业指导"}[
                    item.record_type
                ]
            )
            item.summary = item.summary or item.content or item.text
            if not item.targets:
                item.targets = _targets(item, directory.get(item.source_task, {}))
    from grammosaic.assistant.tasks.interpretation_memory import applicability

    for item in entries:
        if item.bindings and item.applicability == "not_checked":
            scopes = [
                applicability(binding.model_dump(), discussion_target) for binding in item.bindings
            ]
            item.applicability = (
                "unknown"
                if any(scope[0] == "unknown" for scope in scopes)
                else "other_scope"
                if any(scope[0] == "other_scope" for scope in scopes)
                else scopes[0][0]
            )
            item.applicability_note = "\n".join(
                dict.fromkeys(scope[1] for scope in scopes if scope[1])
            )
    by_id = {item.id: item for item in entries}
    for item in entries:
        if item.supersedes in by_id:
            by_id[item.supersedes].superseded_by = item.id
    reviews = _review_index(entries, by_id)
    for item in entries:
        item.judgment_checks = (
            current_judgment_checks(entries, item.id, by_id=by_id, reviews=reviews)
            if item.record_type == "finding"
            else []
        )
    review_dispositions = {
        item.id: _review_dispositions(entries, item.id, by_id=by_id, reviews=reviews)
        for item in entries
    }
    addressed_dependencies = {
        identity: {
            trigger
            for trigger, outcome in dispositions.items()
            if outcome != "pending" and trigger in by_id and by_id[trigger].status != "needs_review"
        }
        for identity, dispositions in review_dispositions.items()
    }
    for item in entries:
        addressed = addressed_dependencies[item.id]
        if item.status == "needs_review" and addressed:
            item.review_reasons = [
                reason
                for reason in item.review_reasons
                if not any(
                    trigger in by_id
                    and reason
                    == f"Explicit supporting record {trigger} is unavailable or needs review."
                    for trigger in addressed
                )
            ]
            if not item.review_reasons:
                item.status = "active"
    for item in entries:
        if item.status == "superseded" or item.action == "retire":
            continue
        pending = [
            f"Judgment check pending for record {trigger}."
            for trigger, outcome in review_dispositions[item.id].items()
            if outcome == "pending"
        ]
        if pending:
            item.status = "needs_review"
            item.review_reasons = list(dict.fromkeys([*item.review_reasons, *pending]))
    from grammosaic.research.judgment_dependencies import enrich_dependencies
    from grammosaic.research.judgment_impacts import project_impacts

    enrich_dependencies(session, research, entries)
    from grammosaic.research.measurement_interpretations import store_for

    project_impacts(
        entries,
        review_dispositions,
        adoption_store=store_for(session),
        research_id=research.id,
    )
    return entries


def read_selected_records(session, research, record_ids):
    """Return the same complete reading for each selected record, resolving shared evidence once."""
    entries = read_records(session, research)
    selected = {item.id: item for item in entries if item.id in record_ids}
    project_evidence_objects(session, research.id, entries, record_ids=selected.keys())
    for item in selected.values():
        if item.operation and item.operation.get("name") == "material_adoption_changed":
            from grammosaic.research.adoption_changes import change_readings

            item.operation = {
                **item.operation,
                "readings": change_readings(session, research.id, item.operation),
            }
    return selected


def read(service, owner, research_id, record_id):
    with service.database.session() as session:
        research = service.owned(session, owner, research_id)
        item = read_selected_records(session, research, {record_id}).get(record_id)
        if item is None:
            raise NotFoundError("研究记录不存在。")
        return item


def _validate_targets(session, research, targets):
    for target in targets:
        if target.kind in {"analysis", "material", "plan", "trial"}:
            field = {
                "analysis": "analyses",
                "material": "materials",
                "plan": "plans",
                "trial": "trials",
            }[target.kind]
            if not any(item["id"] == target.id for item in research.payload.get(field, [])):
                raise NotFoundError("记录指向的研究对象不存在。")
        elif target.kind == "result":
            result = session.get(RelationshipResultRow, target.id)
            job = session.get(RelationshipJobRow, result.run_id) if result else None
            if job is None or job.research_id != research.id:
                raise NotFoundError("记录指向的结果不存在。")
        else:
            model = {
                "preparation": PreparationRow,
                "reduction": ReductionRow,
                "code": CodeRunRow,
                "visualization": VisualizationRow,
                "task": TaskRow,
                "report": ReportRow,
                "job": RelationshipJobRow,
            }[target.kind]
            row = session.get(model, target.id)
            if row is None or row.research_id != research.id:
                raise NotFoundError("记录指向的产物不存在。")
            if target.artifact_name and (
                target.kind != "code"
                or target.artifact_name
                not in {artifact["name"] for artifact in row.payload.get("artifacts", [])}
            ):
                raise NotFoundError("记录指向的原文件不存在。")


def _reviewed_lineage(by_id, identity):
    """Follow corrections without treating changed receipts as scientific resolution."""
    lineage = set()
    item = by_id.get(identity)
    while item and item.id not in lineage:
        lineage.add(item.id)
        prior = by_id.get(item.supersedes)
        if prior is None:
            break
        item = prior
    return lineage


def _review_index(entries, by_id):
    """Index explicit check records once; original judgments are not copied."""
    reviews = {}
    for position, entry in enumerate(entries):
        review = entry.judgment_review
        if review is None:
            continue
        successor = by_id.get(entry.superseded_by)
        seen = set()
        check_replaced = False
        while successor and successor.id not in seen:
            seen.add(successor.id)
            if entry.record_type == "reason" and (
                successor.judgment_review or successor.action == "retire"
            ):
                check_replaced = True
                break
            successor = by_id.get(successor.superseded_by)
        if not check_replaced:
            identities = {review.reviewed_record_id}
            if entry.record_type == "finding":
                identities.add(entry.id)
            for identity in identities:
                reviews.setdefault(identity, []).append((position, entry))
    return reviews


def current_judgment_checks(entries, identity, *, by_id=None, reviews=None):
    """Project the effective check per exact change, including inherited checks."""
    if by_id is None:
        by_id = {entry.id: entry for entry in entries}
    if reviews is None:
        reviews = _review_index(entries, by_id)
    if not reviews:
        return []
    lineage = _reviewed_lineage(by_id, identity)
    relevant = {
        position: entry for ancestor in lineage for position, entry in reviews.get(ancestor, [])
    }
    latest = {}
    for position in sorted(relevant):
        entry = relevant[position]
        for trigger in entry.judgment_review.trigger_record_ids:
            latest[trigger] = entry
    effective = {entry.id for entry in latest.values()}
    return [
        JudgmentCheck(
            record_id=entry.id,
            judgment_review=entry.judgment_review.model_copy(
                update={
                    "trigger_record_ids": [
                        trigger
                        for trigger in entry.judgment_review.trigger_record_ids
                        if latest[trigger].id == entry.id
                    ]
                }
            ),
        )
        for _, entry in sorted(relevant.items())
        if entry.id in effective
    ]


def _review_dispositions(entries, identity, *, by_id=None, reviews=None):
    return {
        trigger: check.judgment_review.outcome
        for check in current_judgment_checks(entries, identity, by_id=by_id, reviews=reviews)
        for trigger in check.judgment_review.trigger_record_ids
    }


def _completed_review_triggers(entries, identity):
    return {
        trigger
        for trigger, outcome in _review_dispositions(entries, identity).items()
        if outcome != "pending"
    }


def unresolved_challenges(entries, judgment_id):
    """Return remaining exact objections, including inherited unresolved issues."""
    by_id = {entry.id: entry for entry in entries}
    lineage = _reviewed_lineage(by_id, judgment_id)
    addressed = _completed_review_triggers(entries, judgment_id)
    return [
        entry
        for entry in entries
        if entry.status != "superseded"
        and entry.action != "retire"
        and entry.id not in addressed
        and lineage.intersection(entry.challenges_record_ids)
        and (entry.concern is None or entry.concern.status in {"open", "unavailable"})
    ]


def _dependency_status(by_id, identity):
    source = by_id.get(identity)
    replacement = source
    seen = set()
    while replacement and replacement.superseded_by and replacement.id not in seen:
        seen.add(replacement.id)
        replacement = by_id.get(replacement.superseded_by)
    return {
        "record_id": identity,
        "status": source.status if source else "unavailable",
        "replacement_id": replacement.id
        if replacement
        and replacement.id != identity
        and replacement.status == "active"
        and replacement.action != "retire"
        else None,
    }


def _save_feedback(entries, item, feedback, previous=()):
    """Report effective dependencies without silently adopting their replacements."""
    if feedback is None:
        return
    by_id = {entry.id: entry for entry in entries}
    before = {entry.id: entry for entry in previous}

    affected = [
        entry
        for entry in entries
        if entry.id in before
        and (entry.status, entry.review_reasons)
        != (before[entry.id].status, before[entry.id].review_reasons)
    ]
    feedback.update(
        status=item.status,
        reading_role=record_reading(item),
        effective=item.status == "active" and item.action != "retire",
        replacement_id=_dependency_status(by_id, item.id)["replacement_id"],
        review_reasons=item.review_reasons,
        judgment_review=item.judgment_review.model_dump(mode="json")
        if item.judgment_review
        else None,
        judgment_review_record_ids=[
            entry.id
            for entry in entries
            if entry.judgment_review and entry.judgment_review.reviewed_record_id == item.id
        ],
        dependencies=[_dependency_status(by_id, identity) for identity in item.related_record_ids],
        challenges=[_dependency_status(by_id, identity) for identity in item.challenges_record_ids],
        unresolved_challenges=[
            {
                "record_id": entry.id,
                "challenges_record_ids": entry.challenges_record_ids,
                "concern": entry.concern.model_dump(mode="json") if entry.concern else None,
            }
            for entry in unresolved_challenges(entries, item.id)
        ],
        affected_records=[
            {
                "record_id": entry.id,
                "status": entry.status,
                "review_reasons": entry.review_reasons,
                **({"upstream_checks": [
                    {"record_id": impact.check_record_id, "trigger_record_id": impact.trigger_record_id}
                    for impact in entry.pending_impacts if impact.check_record_id
                ]} if any(impact.check_record_id for impact in entry.pending_impacts) else {}),
                "dependencies": [
                    _dependency_status(by_id, identity) for identity in entry.related_record_ids
                ],
            }
            for entry in affected
        ],
        instruction="supersedes records historical replacement; related_record_ids are current "
        "supporting dependencies; challenges_record_ids are objections, not falsification. "
        "Read suggested replacements and reconsider affected judgments "
        "before explicitly correcting them; no dependent scientific content was rewritten.",
    )
    if item.closure_review is not None:
        feedback["instruction"] += (
            " This closure records delivery scope and stopping only. It did not revise "
            "any finding. If an interpretation changed, correct or retire that exact "
            "finding with supersedes and link the resulting current findings."
        )


def _cited_observations(session, research_id, evidence, references):
    """Locate the immutable original behind each owned whole or fragment read."""
    from grammosaic.app.evidence.references import original_evidence_location

    cache = dict(evidence)

    def lookup(root):
        if root not in cache:
            cache[root] = session.scalar(
                select(ArtifactRow.payload).join(TaskRow)
                .where(TaskRow.research_id == research_id, ArtifactRow.ref == root).limit(1)
            )
        return cache[root]

    for ref in references:
        original, location = original_evidence_location(evidence[ref.partition("#")[0]], lookup, ref)
        if original and original.get("status") == "ok":
            yield ref, original, location.partition("#")[2]


def _code_read_runs(observations):
    """A selected part of a saved code response retains the originating run."""
    runs = set()
    for _, original, pointer in observations:
        if original.get("tool") not in {"code.read", "code.execute", "code.artifact"}:
            continue
        if pointer not in {"", "/data", "/data/value"} and not pointer.startswith("/data/value/"):
            continue
        value = original["data"]["value"]
        identity = value.get("run_id") or value.get("id")
        if identity and value.get("status") not in {"failed", "cancelled", "queued", "running"}:
            runs.add(identity)
    return runs


def _supporting_artifact_reads(session, research_id, records, targets):
    """A cited current finding can already establish the identity of its saved table/figure."""
    # A pending challenge changes the interpretation's status. It does not change
    # the bytes of an explicitly cited artifact. Supporting-record applicability
    # and supersession are checked independently by the ordinary record lifecycle.
    expected = {}
    for record in records:
        if record.record_type != "finding" or record.status == "superseded" or record.action == "retire":
            continue
        shared = [t for t in targets if t.artifact_name and t in record.targets]
        if not shared:
            continue
        for ref in record.evidence_refs:
            root, _, path = ref.partition("#")
            if path in {"", "/data", "/data/value"} or path.startswith("/data/value/"):
                expected.setdefault((record.source_task or "", root), []).extend(shared)

    observed = []
    for task, receipts in _artifact_directory(session, research_id, set(expected)).items():
        for root, receipt in receipts.items():
            if receipt["status"] == "ok" and receipt["tool"] == "code.artifact":
                value = receipt["data"]["value"]
                observed.extend(
                    t for t in expected[task, root]
                    if (t.id, t.artifact_name) == (value["run_id"], value["name"])
                )
    return observed


def _code_evidence_covers(session, research_id, target, read_runs):
    if not read_runs:
        return False
    if target.id in read_runs:
        return True
    source = session.get(CodeRunRow, target.id)
    if (source is None or source.research_id != research_id
            or source.payload.get("status") != "succeeded"):
        return False
    artifacts = {
        a["name"]: a.get("sha256") for a in source.payload.get("artifacts", [])
        if target.artifact_name is None or a["name"] == target.artifact_name
    }
    # One frozen, directly consumed artifact is inspectable provenance. A prose
    # claim or a transitive chain of summaries does not establish this relation.
    for identity in read_runs:
        summary = session.get(CodeRunRow, identity)
        if (summary is None or summary.research_id != research_id
                or summary.payload.get("status") != "succeeded"):
            continue
        for item in summary.payload.get("resolved_files", []):
            provenance = item.get("provenance") or {}
            artifact = provenance.get("artifact") or {}
            sha = artifacts.get(artifact.get("name"))
            if (item.get("kind") == "artifact" and provenance.get("run_id") == target.id
                    and sha and sha == artifact.get("sha256") == item.get("sha256")):
                return True
    return False


def save(
    service, owner, research_id, command: SaveResearchRecord, *, task_context=None, feedback=None
):
    from grammosaic.app.research.discussions import artifact_binding
    from grammosaic.research.choices import validate_references

    request_hash = hashlib.sha256(
        json.dumps(
            [
                research_id,
                command.model_dump(mode="json", exclude={
                    "evidence_scope", "key_comparisons"
                } - command.model_fields_set),
                sorted(command.model_fields_set.intersection(_PRESERVED_SCIENTIFIC_FIELDS)),
            ],
            sort_keys=True,
        ).encode()
    ).hexdigest()
    # Read cited bodies and derived records before acquiring the short write lock.
    # Only the existing update stamp/record revision and task generation are
    # checked again when committing; numerical artifacts are immutable sources.
    with service.database.session() as session:
        research = service.owned(session, owner, research_id)
        previous = session.get(ReceiptRecord, (owner, command.operation_id))
        if previous:
            if previous.request_hash != request_hash:
                raise ConflictError("记录操作身份已被其他内容使用。")
            entries = read_records(session, research)
            item = next(entry for entry in entries if entry.id == previous.result["id"])
            _save_feedback(entries, item, feedback)
            return item
        stamp = (research.updated_at, revision(session, research_id))
        evidence = validate_references(session, research_id, command.evidence_refs, service=service, owner=owner)
        targets = [*command.targets, *command.motivates]
        _validate_targets(session, research, targets)
        from grammosaic.research.code_views import read_view

        chart_selections = {}
        for target in targets:
            if target.selection_ids:
                chart_selections.setdefault((target.id, target.artifact_name), set()).update(
                    target.selection_ids
                )
        for (run_id, name), ids in chart_selections.items():
            chart = read_view(service, owner, research_id, run_id, name)
            if ids.difference(mark.id for mark in chart.selections):
                raise InvalidInputError(
                    "Unknown selection_ids for the specified chart revision. "
                    "Use code.artifact with this run_id, name and mark_query to find original IDs."
                )
        records = (
            read_records(session, research)
            if command.supersedes
            or command.related_record_ids
            or command.challenges_record_ids
            or command.judgment_review
            else []
        )
        by_id = {item.id: item for item in records}
        prior = by_id.get(command.supersedes)
        if command.supersedes and (
            prior is None or prior.status == "superseded" or prior.action == "retire"
        ):
            raise ConflictError("请读取当前记录，再进行修正。")
        if prior and prior.id.startswith("requirement:"):
            raise ConflictError("请通过专业指导入口修改该项要求。")
        if command.supersedes in command.related_record_ids:
            raise InvalidInputError(
                "The superseded record is historical, not a current supporting dependency. "
                "Remove it from related_record_ids; use supersedes for replacement."
            )
        invalid_dependencies = [
            _dependency_status(by_id, identity)
            for identity in command.related_record_ids
            if (
                identity not in by_id
                or by_id[identity].status == "superseded"
                or by_id[identity].action == "retire"
            )
        ]
        if invalid_dependencies:
            raise InvalidInputError(
                "Supporting records are unavailable or replaced. Read the replacement before "
                "selecting current related_record_ids; no dependency was changed automatically: "
                + json.dumps(invalid_dependencies, ensure_ascii=False)
            )
        missing_challenges = [
            identity for identity in command.challenges_record_ids if identity not in by_id
        ]
        if missing_challenges:
            raise InvalidInputError(
                "Challenged records are unavailable in this research: "
                + json.dumps(missing_challenges, ensure_ascii=False)
            )
        review = command.judgment_review
        if review:
            identities = [review.reviewed_record_id, *review.trigger_record_ids]
            if review.resulting_record_id:
                identities.append(review.resulting_record_id)
            if any(identity not in by_id for identity in identities):
                raise InvalidInputError(
                    "Review references must be existing records in this research"
                )
            reviewed = by_id[review.reviewed_record_id]
            if (
                reviewed.record_type != "finding"
                or reviewed.status == "superseded"
                or reviewed.action == "retire"
            ):
                raise InvalidInputError("Review must name an exact current finding")
            if (
                review.outcome in {"retain", "coexist", "pending"}
                and command.action == "correct"
                and (
                    not prior
                    or prior.record_type != "reason"
                    or not prior.judgment_review
                    or prior.judgment_review.reviewed_record_id != review.reviewed_record_id
                )
            ):
                raise InvalidInputError(
                    "A corrected check must replace a reason checking the same exact finding"
                )
            if review.resulting_record_id:
                other = by_id[review.resulting_record_id]
                if (
                    other.id == reviewed.id
                    or other.record_type != "finding"
                    or other.status == "superseded"
                    or other.action == "retire"
                ):
                    raise InvalidInputError("Coexist requires a distinct current finding")
            if not command.evidence_refs and not command.related_record_ids:
                raise InvalidInputError(
                    "A judgment check must cite its actual supporting evidence or records"
                )
        scientific_fields = {
            field: getattr(prior, field)
            if prior and field not in command.model_fields_set
            else getattr(command, field)
            for field in _PRESERVED_SCIENTIFIC_FIELDS
        }
        if command.material_dependencies is None:
            scientific_fields["material_dependencies"] = prior.material_dependencies if prior else []
        if (prior and "evidence_scope" not in command.model_fields_set and command.evidence_refs
                and set(command.evidence_refs) != set(prior.evidence_refs)):
            scientific_fields["evidence_scope"] = None
        from grammosaic.research.judgment_dependencies import validate_dependencies

        try:
            validate_dependencies(session, research_id, scientific_fields["material_dependencies"])
        except (KeyError, ValueError) as error:
            raise InvalidInputError(
                "Material dependencies must reference exact adopted content in this research"
            ) from error
        effective_challenges = scientific_fields["challenges_record_ids"]
        if set(effective_challenges) & set(command.related_record_ids):
            raise InvalidInputError("A record cannot be both supporting and challenged")
        if command.supersedes in effective_challenges:
            raise InvalidInputError(
                "Use supersedes alone for the historical record being corrected"
            )
        if scientific_fields["judgment_kind"] is not None and command.record_type != "finding":
            raise InvalidInputError("judgment_kind classifies findings only")
        effective_targets = command.targets or (prior.targets if prior else [])
        if not effective_targets and review:
            effective_targets = by_id[review.reviewed_record_id].targets
        effective_refs = command.evidence_refs or (prior.evidence_refs if prior else [])
        key_comparisons = read_key_comparisons(
            service, owner, research_id, command.key_comparisons or []
        )
        if (
            prior
            and command.record_type == "finding"
            and command.action == "correct"
            and command.key_comparisons is None
            and effective_targets == prior.targets
            and set(effective_refs) == set(prior.evidence_refs)
        ):
            key_comparisons = prior.key_comparisons
        if (
            command.record_type == "finding"
            and scientific_fields["judgment_kind"] != "hypothesis"
            and command.action != "retire"
            and not effective_refs
            and not command.related_record_ids
        ):
            raise InvalidInputError("研究发现需要引用已读取的依据或已有研究记录。")
        if effective_refs != command.evidence_refs:
            evidence = validate_references(session, research_id, effective_refs, service=service, owner=owner)
        from grammosaic.app.evidence.references import selected_source_observation

        observations = list(_cited_observations(session, research_id, evidence, effective_refs))
        source_readings = [
            {"reference": ref, **reading} for ref, original, pointer in observations
            if (reading := selected_source_observation(original, pointer)) is not None
        ]
        if (
            command.record_type == "finding"
            and scientific_fields["judgment_kind"] != "hypothesis"
            and command.action != "retire"
        ):
            code_targets = [target for target in effective_targets if target.kind == "code"]
            read_runs = _code_read_runs(observations) if code_targets else set()
            remaining = [
                target for target in code_targets
                if not _code_evidence_covers(session, research_id, target, read_runs)
            ]
            associated = _supporting_artifact_reads(
                session, research_id, (by_id[i] for i in command.related_record_ids), remaining
            ) if remaining and command.related_record_ids else []
            for target in remaining:
                if target not in associated:
                    if target.artifact_name:
                        reader = (
                            f"code.artifact(run_id={target.id!r}, name={target.artifact_name!r})"
                        )
                    else:
                        reader = f"code.read(run_id={target.id!r})"
                    raise InvalidInputError(
                        "A code finding must cite successful read evidence from its exact run "
                        "or a successful run consuming its exact saved artifact. "
                        f"Target run: {target.id}; directly read runs: "
                        f"{', '.join(sorted(read_runs)) or '(none)'}. "
                        f"Read the saved target using {reader}. "
                        "Cite the result_ref returned by that read in evidence_refs."
                    )
        bindings = []
        for artifact in evidence.values():
            binding = artifact_binding(artifact)
            if binding and binding not in bindings:
                bindings.append(binding)
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        research = service.owned(session, owner, research_id)
        task = service.check_task(session, research_id, task_context)
        previous = session.get(ReceiptRecord, (owner, command.operation_id))
        if previous:
            if previous.request_hash != request_hash:
                raise ConflictError("记录操作身份已被其他内容使用。")
            entries = read_records(session, research)
            item = next(entry for entry in entries if entry.id == previous.result["id"])
            _save_feedback(entries, item, feedback)
            return item
        if (research.updated_at, revision(session, research_id)) != stamp:
            raise ConflictError("研究记录已更新，请读取当前内容后再保存。")
        touch(session, research, task)
        item = MemoryEntry(
            id=str(uuid4()),
            kind="evidence"
            if command.record_type == "finding"
            and scientific_fields["judgment_kind"] != "hypothesis"
            else "suggestion",
            **command.model_dump(
                exclude={"operation_id", "targets", "key_comparisons", *scientific_fields}
            ),
            targets=effective_targets,
            key_comparisons=key_comparisons,
            source_readings=source_readings,
            quantity_readings=[
                reading for ref, original, pointer in observations
                for reading in cited_quantities(ref, original, pointer)
            ] if command.record_type == "finding" and command.action != "retire" else [],
            **scientific_fields,
            text=command.content,
            source_task=task.id if task else None,
            origin=service.choice_origin(task),
            created_at=research.updated_at,
            bindings=bindings or (prior.bindings if prior and set(effective_refs) == set(prior.evidence_refs) else []),
        )
        if prior:
            for field in ("targets", "motivates", "evidence_refs"):
                if not getattr(item, field):
                    setattr(item, field, getattr(prior, field))
        session.add(
            MemoryRow(
                id=item.id,
                research_id=research_id,
                revision=revision(session, research_id) + 1,
                payload=item.model_dump(mode="json"),
            )
        )
        session.flush()
        entries = read_records(session, research)
        item = next(entry for entry in entries if entry.id == item.id)
        _save_feedback(entries, item, feedback, records)
        session.add(
            ReceiptRecord(
                owner_id=owner,
                operation_id=command.operation_id,
                request_hash=request_hash,
                result=item.model_dump(mode="json"),
            )
        )
        session.commit()
        return item
