"""Research content and operations shared by the workbench and assistant."""

import json
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import JSON, func, select, text
from sqlalchemy.exc import OperationalError

from grammosaic.app.research.contracts import ViewState
from grammosaic.app.storage import (
    ActivitySourceRow,
    ProposalRecord,
    ReceiptRecord,
    ResearchRecord,
    RevisionRecord,
    TaskRow,
)
from grammosaic.data.sources.frozen import FrozenAssetChangedError
from grammosaic.errors import (
    AssetChangedError,
    ConflictError,
    NotFoundError,
    ResearchReadInterrupted,
    StaleVersionError,
    UnreadableResearchError,
)
from grammosaic.platform.time import utc_now
from grammosaic.research import choices
from grammosaic.research.deletion import creation_identity, delete_research, deletion_records
from grammosaic.research.objects import ChoiceOrigin
from grammosaic.research.operation_basis import record_operation, resolve_basis
from grammosaic.research.operation_receipts import read_receipt, request_digest, scoped_result
from grammosaic.research.privacy import finish_deletion


class ViewPositionChanged(ConflictError):
    """Only a superseded navigation position may be retried against a fresh view."""

    code = "view_position_changed"
    user_message = "浏览位置已在其他窗口更新。"


def now():
    return utc_now().isoformat()


def output(record, *, view=None):
    from grammosaic.research.shelf_delivery import pending_shelf_items

    delegations = record.payload.get("delegations", [])
    return {
        **record.payload,
        "pending_shelf_item_ids": [
            item["id"]
            for delegation in delegations
            if delegation["status"] in {"active", "waiting", "delivering", "needs_input", "blocked"}
            for item in pending_shelf_items(record.payload, delegation)
        ],
        "id": record.id,
        "analyses": record.payload.get("analyses", []),
        "files": record.payload.get("files", []),
        "version": record.version,
        "view_version": record.view_version,
        "view": record.view if view is None else view,
        "updated_at": record.updated_at,
    }


def validate_output(value):
    from grammosaic.app.research.contracts.research import ResearchOut

    try:
        return ResearchOut.model_validate(value)
    except ValidationError as error:
        raise UnreadableResearchError() from error


def open_record(record):
    """Apply the actual browser read contract, including the saved view."""
    try:
        value = output(record)
    except (AttributeError, KeyError, TypeError) as error:
        # The pending shelf projection can encounter a malformed nested record
        # before the response model has had a chance to validate it.
        raise UnreadableResearchError() from error
    validate_output(value)
    return value


class ResearchService:
    def __init__(self, database, evidence, *, config=None):
        from grammosaic.config import ResourceConfig
        from grammosaic.research.code_measurements import PreviewTables
        from grammosaic.research.code_scheduling import CalculationScheduler
        from grammosaic.research.directory import ResearchDirectory

        self.config = config or ResourceConfig()
        self.database, self.evidence = database, evidence
        self.directory = ResearchDirectory()
        self.preview_tables = PreviewTables()
        self.numerical_executor = CalculationScheduler(self.config.calculation_slots)

    def exploration_assets(self):
        """Use current public facts independently of prepared scientific inputs."""
        foundation = self.evidence.foundation
        foundation.check()
        return foundation

    def owned(self, session, owner, identity, *, deleting=False):
        query = deletion_records() if deleting else select(ResearchRecord)
        record = session.scalar(
            query.where(
                ResearchRecord.id == identity, ResearchRecord.owner_id == owner
            )
        )
        if record is None:
            raise NotFoundError
        return record

    def require_owner(self, session, owner, identity):
        """Authorize access to an independently stored artifact or event."""
        found = session.scalar(
            select(ResearchRecord.id).where(
                ResearchRecord.id == identity, ResearchRecord.owner_id == owner
            )
        )
        if found is None:
            raise NotFoundError

    @staticmethod
    def _owned_columns(session, owner, identity, *columns):
        row = session.execute(
            select(*columns).where(ResearchRecord.id == identity, ResearchRecord.owner_id == owner)
        ).one_or_none()
        if row is None:
            raise NotFoundError
        return row

    def delivery_index(self, session, owner, identity):
        """The delivery list needs only material identities and their current labels."""
        items = func.json_each(ResearchRecord.payload, "$.materials").table_valued("value")
        labels = (
            select(func.json_group_array(func.json_object(
                "id", func.json_extract(items.c.value, "$.id"),
                "name", func.json_extract(items.c.value, "$.name"),
            )))
            .select_from(items)
            .correlate(ResearchRecord)
            .scalar_subquery()
        )
        return self._owned_columns(
            session, owner, identity, ResearchRecord.id,
            func.json_object("materials", func.json(labels), type_=JSON).label("payload"),
        )

    def read_requirement(self, owner, identity, requirement_id):
        """Return the original wording, scope and revisions for one owned requirement."""
        with self.database.session() as session:
            (items,) = self._owned_columns(
                session, owner, identity, ResearchRecord.payload["requirements"]
            )
        for item in items or ():
            if item["id"] == requirement_id:
                return item
        raise NotFoundError("Research requirement not found")

    def assistant_state(self, owner, identity, *, normalized=False):
        """Read scientific research with a neutral view instead of browser navigation."""
        with self.database.session() as session:
            record = self._owned_columns(
                session,
                owner,
                identity,
                ResearchRecord.id,
                ResearchRecord.payload,
                ResearchRecord.version,
                ResearchRecord.view_version,
                ResearchRecord.updated_at,
            )
            view = ViewState().model_dump(mode="json")
            value = output(record, view=view)
            validated = validate_output(value)
        return validated.model_dump() if normalized else value

    def list(self, owner):
        try:
            with self.database.session() as session:
                session.execute(text("BEGIN"))
                return self.directory.list(session, owner)
        except (OperationalError, OSError) as error:
            raise ResearchReadInterrupted() from error

    def get(self, owner, identity, *, include_processing=False):
        try:
            with self.database.session() as s:
                if include_processing:
                    s.execute(text("BEGIN"))
                value = open_record(self.owned(s, owner, identity))
                if include_processing:
                    from grammosaic.app.research.processing_drafts import processing_drafts

                    value["processing_drafts"] = processing_drafts(s, identity)
                return value
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise UnreadableResearchError() from error
        except (OperationalError, OSError) as error:
            raise ResearchReadInterrupted() from error

    def history(self, owner, identity):
        with self.database.session() as s:
            self.owned(s, owner, identity)
            return [
                r.payload
                for r in s.scalars(
                    select(RevisionRecord)
                    .where(RevisionRecord.research_id == identity)
                    .order_by(RevisionRecord.version)
                )
            ]

    def proposal(self, owner, identity, proposal_id):
        with self.database.session() as s:
            record = self.owned(s, owner, identity)
            p = s.get(ProposalRecord, proposal_id)
            if p is None or p.research_id != identity:
                raise NotFoundError
            return choices.proposal_view(p, record)

    def proposals(self, owner, identity):
        with self.database.session() as session:
            record = self.owned(session, owner, identity)
            return [
                choices.proposal_view(row, record)
                for row in session.scalars(
                    select(ProposalRecord).where(ProposalRecord.research_id == identity)
                )
            ]

    def command(
        self, owner, action, request, identity=None, proposal_id=None, *, task_context=None,
        defer_cleanup=None,
    ):
        body = request.model_dump()
        if action == "view" and "continuity" not in request.view.model_fields_set:
            body["view"].pop("continuity", None)
        operation = body["operation_id"]
        digest = request_digest(action, identity, proposal_id, body)
        measurement_readings = {}
        if action == "save_trial_materials" or (
            action == "resolve_proposal" and body["outcome"] == "adopt"
        ):
            from grammosaic.research.measurement_interpretations import prepare_readings

            with self.database.session() as session:
                current = self.owned(session, owner, identity)
                if action == "save_trial_materials":
                    measurements = [
                        item["measurement"]
                        for item in (current.payload.get("trial") or {}).get("variables", [])
                    ]
                else:
                    proposal = session.get(ProposalRecord, proposal_id)
                    if proposal is None or proposal.research_id != identity:
                        raise NotFoundError
                    measurements = proposal.payload.get("measurements", [])
            measurement_readings = prepare_readings(self, owner, identity, measurements)
        with self.database.session() as s:
            # The write lock covers ownership, version comparison, mutations and the receipt.
            s.execute(text("BEGIN IMMEDIATE"))
            previous = read_receipt(s, owner, operation, digest)
            if previous is not None:
                if action == "delete":
                    s.rollback()
                    finish_deletion(self, previous["id"], defer_cleanup=defer_cleanup)
                return previous
            task = self.check_task(s, identity, task_context)
            origin = self.choice_origin(s, task)
            if task is not None:
                from grammosaic.research.autoresearch import active_for_task

                active_for_task(self.owned(s, owner, identity), task)
            record = (
                self.owned(s, owner, identity, deleting=action == "delete") if identity else None
            )
            result = (
                delete_research(s, owner, record, body)
                if action == "delete"
                else self._apply(
                    s,
                    owner,
                    action,
                    body,
                    record,
                    proposal_id,
                    origin=origin,
                    measurement_readings=measurement_readings,
                )
            )
            if task is not None and result.get("status") == "pending":
                task.payload = {
                    **task.payload,
                    "committed_proposals": [*task.payload.get("committed_proposals", []), result],
                }
            if record is not None and action not in {"view", "delete"}:
                from grammosaic.research.activities import record_operation_sources

                # More specific scientific operations already register their sources.
                retained = s.scalar(
                    select(ActivitySourceRow.id)
                    .where(
                        ActivitySourceRow.research_id == record.id,
                        ActivitySourceRow.kind == "operation",
                        ActivitySourceRow.source_id.startswith(operation + ":", autoescape=True),
                    )
                    .limit(1)
                )
                if retained is None:
                    targets = (
                        [{"kind": "material", "id": proposal_id}]
                        if action == "rename_material"
                        else []
                    )
                    record_operation_sources(
                        s,
                        record,
                        operation_id=operation,
                        operation=action,
                        origin=origin,
                        inputs=[],
                        outputs=[],
                        targets=targets,
                        outcome="succeeded",
                    )
            receipt = scoped_result(identity, result) if identity and action != "delete" else result
            s.add(
                ReceiptRecord(
                    owner_id=owner,
                    operation_id=operation,
                    request_hash=digest,
                    result=receipt,
                )
            )
            s.commit()
        if action == "delete":
            self.directory.discard(owner, identity)
            self.preview_tables.discard(owner, identity)
            finish_deletion(self, result["id"], defer_cleanup=defer_cleanup)
        return result

    def revision(self, session, record, reason):
        session.add(
            RevisionRecord(
                id=str(uuid4()),
                research_id=record.id,
                version=record.version,
                payload={"reason": reason, "research": output(record)},
            )
        )

    def _apply(
        self, s, owner, action, body, r, proposal_id, *, origin=None, measurement_readings=None
    ):
        origin = origin or ChoiceOrigin(actor="user")
        if action == "create":
            question = (body.get("question") or "").strip()
            r = ResearchRecord(
                id=creation_identity(s, owner, body["operation_id"]),
                owner_id=owner,
                version=1,
                view_version=1,
                updated_at=now(),
                payload={
                    "web_search_enabled": body["web_search_enabled"],
                    "title": question[:200] if body.get("question") else body["title"],
                    "question": question,
                    "goal_origin": origin.model_dump(mode="json") if question else None,
                    "notes": "",
                    "bag": [],
                    "materials": [],
                    "literature": [],
                    "exclusions": [],
                    "requirements": [],
                    "delegations": [],
                    "exploration": None,
                    "analyses": [],
                    "trial": None,
                    "products": [],
                    "reductions": [],
                },
                view=ViewState().model_dump(),
            )
            s.add(r)
            s.flush()
            self.revision(s, r, "created")
            return output(r)
        if action in {"edit", "save_goal"}:
            if action == "save_goal" and not body["text"].strip():
                raise ConflictError("研究方向需要有实际内容。")
            requested = (
                {"question": body["text"]} if action == "save_goal"
                else {key: body[key] for key in ("title", "question", "notes")}
            )
            if action == "edit" and body.get("web_search_enabled") is not None:
                requested["web_search_enabled"] = body["web_search_enabled"]
            base_version = body["expected_version"]
            if base_version == r.version:
                before = r.payload
            else:
                # A refresh, upload or permission change may advance the study
                # while another field is being edited. Preserve JSON booleans.
                fields = RevisionRecord.payload["research"]
                previous = s.execute(
                    select(*(fields[key].as_boolean() if key == "web_search_enabled"
                             else fields[key].as_string() for key in requested))
                    .where(RevisionRecord.research_id == r.id, RevisionRecord.version <= base_version)
                    .order_by(RevisionRecord.version.desc()).limit(1)
                ).first()
                if previous is None or base_version > r.version:
                    raise ConflictError("找不到此次编辑依据的研究说明版本。")
                before = dict(zip(requested, previous, strict=True))
            current = {key: r.payload.get(key) for key in requested}
            changes = {
                key: value for key, value in requested.items()
                if value != before.get(key) and value != current[key]
            }
            if any(current[key] != before.get(key) for key in changes):
                raise ConflictError("正在编辑的内容已被更新，请读取当前内容后再保存。")
            if not changes:
                return output(r)
            if "question" in changes:
                changes["goal_origin"] = origin.model_dump(mode="json")
            r.payload = {**r.payload, **changes}
            r.version += 1
            r.updated_at = now()
            self.revision(s, r, "edited" if action == "edit" else "goal_updated")
            return output(r)
        if action == "rename_material":
            name = body["name"].strip()
            if not name:
                raise ConflictError("材料名称不能为空")
            registry = {item["id"]: item for item in r.payload["materials"]}
            if proposal_id not in registry:
                raise NotFoundError("材料不属于本研究")
            registry[proposal_id] = {**registry[proposal_id], "name": name}
            r.payload = {**r.payload, "materials": list(registry.values())}
            r.updated_at = now()
            return output(r)
        if action == "exclude_object":
            from grammosaic.research.materials import excluded

            registry = {item["id"]: item for item in r.payload["materials"]}
            if body["kind"] == "material" and body["id"] not in registry:
                raise NotFoundError("材料不属于本研究")
            entry = {
                "kind": body["kind"],
                "id": body["id"],
                "reason": body["reason"].strip(),
                "origin": origin.model_dump(mode="json"),
            }
            r.payload = {
                **r.payload,
                "exclusions": [
                    item
                    for item in r.payload["exclusions"]
                    if (item["kind"], item["id"]) != (entry["kind"], entry["id"])
                ]
                + [entry],
                "bag": [
                    identity
                    for identity in r.payload["bag"]
                    if not excluded(entry, registry[identity])
                ],
            }
            r.updated_at = now()
            return output(r)
        if action == "restore_exclusion":
            r.payload = {
                **r.payload,
                "exclusions": [
                    item
                    for item in r.payload["exclusions"]
                    if [item["kind"], item["id"]] != proposal_id
                ],
            }
            r.updated_at = now()
            return output(r)
        if action == "view":
            from grammosaic.app.research.continuity import preserve_view_continuity

            body["view"] = preserve_view_continuity(
                r.view, body["view"], continuity_explicit="continuity" in body["view"]
            )
            if body["expected_version"] < r.view_version:
                raise ViewPositionChanged
            if body["expected_version"] > r.view_version:
                raise ConflictError("View version changed")
            if body["view"].get("card"):
                self.validate_measurements(r, [body["view"]["card"]])
            from grammosaic.research.analyses import get as get_analysis

            for analysis_id in [
                body["view"].get("active_analysis_id"),
                *body["view"].get("open_analysis_ids", []),
            ]:
                if analysis_id is not None:
                    get_analysis(r, analysis_id)
            code_reading = body["view"].get("code_reading")
            if code_reading:
                from grammosaic.research.code import validate_reading

                validate_reading(s, r.id, **code_reading)
            r.view = body["view"]
            r.view_version += 1
            return output(r)
        if action in {"save_trial_materials", "discard_trial"}:
            basis = resolve_basis(s, r, body.get("operation_basis"))
            inputs = [
                dict(item)
                for item in (r.payload.get("trial") or {}).get("variables", [])
                if item["id"] in body.get("item_ids", [])
            ]
            result = self.apply_trial(r, action, body, readings=measurement_readings)
            if action == "save_trial_materials":
                selected = {
                    item["source_material_id"]
                    for item in result["trial"]["variables"]
                    if item["id"] in body["item_ids"]
                }
                outputs = [item for item in r.payload["materials"] if item["id"] in selected]
                record_operation(
                    s,
                    r,
                    operation_id=body["operation_id"],
                    operation="working_materials_saved",
                    basis=basis,
                    inputs=inputs,
                    outputs=outputs,
                    targets=[{"kind": "material", "id": item["id"]} for item in outputs],
                    origin=origin,
                )
            return result
        if action == "propose_measurements":
            result = choices.create_proposal(
                self, s, r, choices.ProposeMeasurements.model_validate(body), origin
            )
            r.updated_at = now()
            return result
        if action == "resolve_proposal":
            p = s.get(ProposalRecord, proposal_id)
            if p is None or p.research_id != r.id:
                raise NotFoundError
            choices.resolve_proposal(
                self,
                s,
                owner,
                r,
                p,
                choices.ResolveProposal.model_validate(body),
                readings=measurement_readings,
            )
            r.updated_at = now()
            return output(r)
        if action == "save_requirement":
            source_task = s.get(TaskRow, origin.task_id) if origin.task_id else None
            references = [
                ref["request"]
                for ref in (source_task.payload.get("references", []) if source_task else [])
                if ref["kind"] in {"code", "visualization", "exploration", "research_path"}
            ]
            choices.save_requirement(
                r,
                choices.SaveRequirement.model_validate(body),
                origin,
                references=references,
                session=s,
            )
            r.updated_at = now()
            return output(r)
        if action == "remove_requirement":
            choices.withdraw_requirement(r, proposal_id, body["expected_version"], origin)
            r.updated_at = now()
            return output(r)
        raise ValueError("Unknown command")


    def require_adopted_variables(self, record, identities):
        """New work uses adopted materials; removing shelf items preserves saved research."""
        payload = record.payload
        adopted = {item["measurement"]["id"] for item in payload["materials"]}
        adopted.update(item["measurement"]["id"] for item in payload.get("products", []))
        trial = payload.get("trial")
        if trial:
            adopted.update(item["measurement"]["id"] for item in trial["variables"])
        missing = set(identities) - adopted
        if missing:
            raise ConflictError("请先将所选变量保存到本研究，再进行探索、试验或分析。")

    def validate_measurements(self, record, variables):
        products = {
            p["measurement"]["id"]: p["measurement"] for p in record.payload.get("products", [])
        }
        originals = []
        for value in variables:
            if value["id"] in products:
                if value != products[value["id"]]:
                    raise ConflictError("加工产物身份不一致")
            else:
                originals.append(value)
        if originals:
            self.evidence.measurements(originals)

    def normalize_material_scopes(self, variables, established):
        from grammosaic.research.material_scope import normalize_scope

        normalized = {}
        existing = {json.dumps(item["scope"], sort_keys=True) for item in established}
        assets = None
        for item in variables:
            key = json.dumps(item.scope.model_dump(), sort_keys=True)
            if key in existing:
                continue
            if key not in normalized:
                conditions = item.scope.model_dump(exclude={"kind"})
                if any(conditions.values()):
                    assets = assets or self.exploration_assets()
                normalized[key] = normalize_scope(assets, item.scope)
            item.scope = normalized[key]

    def _add_variables(
        self, record, variables, restore_excluded=False, *, material_ids=(), readings=None
    ):
        from grammosaic.research.materials import material_for, publish_materials

        self.validate_measurements(record, variables)
        registry = {v["id"]: v for v in record.payload["materials"]}
        if not set(material_ids) <= registry.keys():
            raise ConflictError("材料不属于本研究")
        values = [registry[identity] for identity in material_ids]
        for measurement in {(item["id"], item["sha256"]): item for item in variables}.values():
            definition = readings[measurement["id"]].measurement
            side = definition.object_kind
            value = material_for(
                dict(measurement=measurement, name=definition.name, scope={"kind": side})
            )
            values.append(registry.get(value["id"], value))
        publish_materials(record, values, restore_excluded=restore_excluded, readings=readings)
        record.updated_at = now()
        return [value["id"] for value in values]

    def read_literature(self, owner, research_id, request):
        from research_literature.search.knowledge_base import material_metadata

        from grammosaic.research.bibliography import (
            acquired_material,
            catalogue_material,
            selection_key,
        )
        from grammosaic.research.objects import AddLiterature

        request = AddLiterature.model_validate(request)
        if request.source_ref:
            from grammosaic.research.evidence_readings import (
                LocatedValue,
                saved_literature_context,
            )

            try:
                artifact, selection = saved_literature_context(
                    self, owner, research_id, request.source_ref
                )
            except ValueError as error:
                raise ConflictError(str(error)) from error
            ref = selection.object_ref
            if selection_key(ref) == selection_key(request.source_ref):
                ref = request.source_ref
            value = selection.value
            source = value["source"]
            release = source.get("release") or (artifact.get("resource_versions") or {}).get(
                "literature"
            )
            if source.get("kind") not in {"web", "upload"} and not source.get("title"):
                try:
                    metadata = material_metadata(
                        self.config.literature_root, source["work_id"], release
                    )
                except (KeyError, ValueError) as error:
                    raise ConflictError("无法从该馆藏版本确认作品信息。") from error
                value = {**value, "source": {**metadata, **source, "title": metadata["title"]}}
            return acquired_material(LocatedValue(ref, value), release=release)
        self.get(owner, research_id)
        try:
            value = material_metadata(self.config.literature_root, request.work_id, request.release)
        except KeyError as error:
            raise NotFoundError("文献不在当前目录中。") from error
        except ValueError as error:
            raise ConflictError(str(error)) from error
        return catalogue_material(value)

    def add_literature(self, owner, research_id, request, *, task_context=None, retained=None):
        from grammosaic.research.bibliography import retain
        from grammosaic.research.objects import AddLiterature

        request = AddLiterature.model_validate(request)
        materials = [self.read_literature(owner, research_id, request)]
        for item in request.other_readings:
            materials.append(
                self.read_literature(owner, research_id, {"source_ref": item.source_ref})
            )
        basis = [
            self.read_literature(owner, research_id, {"source_ref": ref})["source_ref"]
            for ref in request.basis_refs
        ]
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            record = self.owned(session, owner, research_id)
            self.check_task(session, research_id, task_context)
            works, value = retain(record.payload.get("literature", []), materials, request, basis)
            record.payload = {**record.payload, "literature": works}
            record.updated_at = now()
            session.commit()
            if retained is not None:
                retained.append(value)
            return output(record)

    def remove_literature(self, owner, research_id, work_id, *, task_context=None):
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            record = self.owned(session, owner, research_id)
            self.check_task(session, research_id, task_context)
            record.payload = {
                **record.payload,
                "literature": [
                    v for v in record.payload.get("literature", []) if v["work_id"] != work_id
                ],
            }
            record.updated_at = now()
            session.commit()
            return output(record)

    def add_variables(
        self,
        owner,
        research_id,
        variables,
        restore_excluded=False,
        *,
        material_ids=(),
        task_context=None,
        adopted_ids=None,
    ):
        values = [v.model_dump() if hasattr(v, "model_dump") else v for v in variables]
        from grammosaic.research.measurement_interpretations import prepare_readings

        readings = prepare_readings(self, owner, research_id, values)
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            record = self.owned(session, owner, research_id)
            task = self.check_task(session, research_id, task_context)
            previous = set(record.payload["bag"])
            selected = self._add_variables(
                record, values, restore_excluded, material_ids=material_ids, readings=readings
            )
            added = [
                m
                for m in record.payload["materials"]
                if m["id"] in set(record.payload["bag"]) - previous
            ]
            if added:
                from grammosaic.research.activities import record_operation_sources

                record_operation_sources(
                    session,
                    record,
                    operation_id=uuid4().hex,
                    operation="materials_added",
                    origin=self.choice_origin(session, task),
                    inputs=[],
                    outputs=added,
                    targets=[{"kind": "material", "id": m["id"]} for m in added],
                    outcome="succeeded",
                )
            session.commit()
            if adopted_ids is not None:
                adopted_ids.extend(dict.fromkeys(selected))
            return output(record)

    def remove_variable(self, owner, research_id, material_id, *, task_context=None):
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            record = self.owned(session, owner, research_id)
            task = self.check_task(session, research_id, task_context)
            if material_id not in {item["id"] for item in record.payload["materials"]}:
                raise NotFoundError("材料不属于本研究")
            if material_id in record.payload["bag"]:
                from grammosaic.research.activities import record_operation_sources

                record_operation_sources(
                    session,
                    record,
                    operation_id=uuid4().hex,
                    operation="material_removed",
                    origin=self.choice_origin(session, task),
                    inputs=[],
                    outputs=[],
                    targets=[{"kind": "material", "id": material_id}],
                    outcome="succeeded",
                )
            record.payload = {
                **record.payload,
                "bag": [identity for identity in record.payload["bag"] if identity != material_id],
            }
            record.updated_at = now()
            session.commit()
            return output(record)

    def rename_material(self, owner, research_id, material_id, command, *, task_context=None):
        return self.command(
            owner, "rename_material", command, research_id, material_id, task_context=task_context
        )

    def exclude_object(self, owner, research_id, command, *, task_context=None):
        if command.kind == "measurement":
            research = self.get(owner, research_id)
            if command.id not in {m["measurement"]["id"] for m in research["materials"]}:
                self.evidence.card(command.id)
        return self.command(
            owner, "exclude_object", command, research_id, task_context=task_context
        )

    def restore_exclusion(self, owner, research_id, kind, identity, command, *, task_context=None):
        if kind not in {"material", "measurement"}:
            raise ConflictError("未知排除对象类型")
        return self.command(
            owner,
            "restore_exclusion",
            command,
            research_id,
            [kind, identity],
            task_context=task_context,
        )

    def save_exploration(self, owner, research_id, query, *, task_context=None):
        if query and query.input_materials:
            self.normalize_material_scopes(query.input_materials, ())
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            record = self.owned(session, owner, research_id)
            self.check_task(session, research_id, task_context)
            if query is not None:
                from grammosaic.research.measurement_interpretations import exploration_inputs

                exploration_inputs(session, research_id, record.payload, query)
            record.payload = {
                **record.payload,
                "exploration": query.model_dump() if query else None,
            }
            record.updated_at = now()
            session.commit()
            return output(record)

    def exploration_parameters(self, owner, research_id, query):
        from grammosaic.research.measurement_interpretations import exploration_inputs
        from grammosaic.research.objects import ResearchExplorationQuery
        from grammosaic.research.transforms import saved_products

        with self.database.session() as session:
            record = self.owned(session, owner, research_id)
            request = ResearchExplorationQuery.model_validate(query)
            inputs = exploration_inputs(session, research_id, record.payload, request)
            products = saved_products(
                session,
                research_id,
                list(dict.fromkeys(reading.measurement.id for _, reading in inputs)),
            )
        return request, inputs, products

    def read_exploration(
        self, owner, research_id, query, *, full_population=False, include_sample_observations=False
    ):
        from grammosaic.research.common_samples import freeze
        from grammosaic.research.material_description import describe_materials

        request, inputs, products = self.exploration_parameters(owner, research_id, query)
        try:
            return describe_materials(
                self.exploration_assets(),
                self.evidence,
                request,
                inputs,
                products,
                full_population=full_population,
                include_sample_observations=include_sample_observations,
                save_sample=lambda population, sample: freeze(self, owner, research_id, population, sample),
            )
        except FrozenAssetChangedError as error:
            raise AssetChangedError(str(error)) from error

    def measurement_reading(
        self, owner, research_id, material_id, *,
        adoption_digest=None, include_current_material=False,
    ):
        from grammosaic.research.measurement_interpretations import read
        from grammosaic.research.publication import linked_reading

        reading = read(
            self,
            owner,
            research_id,
            material_id,
            adoption_digest=adoption_digest,
            include_current_material=include_current_material,
        )
        return linked_reading(self, reading)

    def source_measurement_reading(self, identifier):
        from grammosaic.errors import InvalidInputError
        from grammosaic.research.measurement_interpretations import source_read

        if identifier not in self.evidence.cards:
            raise InvalidInputError("Unknown measurement in the installed source catalogue")
        from grammosaic.research.publication import linked_reading

        return linked_reading(self, source_read(self, identifier))

    def source_measurement_details(
        self, identifier, *, document_id=None, section_id=None, include_codes=False
    ):
        """Read source documentation on demand, independently of research interpretation."""
        from grammosaic.data.variables.source_details import source_details
        from grammosaic.research.publication import linked_details

        result = source_details(
            self.evidence,
            identifier,
            document_id=document_id,
            section_id=section_id,
            include_codes=include_codes,
        )
        return linked_details(self, result, document_id=document_id, section_id=section_id)

    def save_measurement_interpretation(
        self, owner, research_id, material_id, command, *, task_context=None
    ):
        from grammosaic.research.measurement_interpretations import save
        from grammosaic.research.publication import linked_reading

        result = save(self, owner, research_id, material_id, command, task_context=task_context)
        return linked_reading(self, result)

    def transform_materials(self, owner, research_id, command, *, task_context=None):
        from grammosaic.research.transforms import execute

        return execute(self, owner, research_id, command, task_context=task_context)

    def scope_materials(self, owner, research_id, command, *, task_context=None):
        from grammosaic.research.materials import scope_materials

        return scope_materials(self, owner, research_id, command, task_context=task_context)

    def select_material_categories(self, owner, research_id, command, *, task_context=None):
        from grammosaic.research.materials import select_material_categories

        return select_material_categories(
            self, owner, research_id, command, task_context=task_context
        )

    def select_material_reduction_components(
        self, owner, research_id, calculation_id, command, *, task_context=None
    ):
        from grammosaic.research.transforms import select_components

        return select_components(
            self,
            owner,
            research_id,
            calculation_id,
            command,
            task_context=task_context,
        )

    def transform(self, owner, research_id, variable_id):
        from grammosaic.research.transforms import read

        return read(self, owner, research_id, variable_id)

    def reduction(self, owner, research_id, calculation_id):
        from grammosaic.research.transforms import read_reduction

        return read_reduction(self, owner, research_id, calculation_id)


    def save_goal(self, owner, research_id, command, *, task_context=None):
        return self.command(owner, "save_goal", command, research_id, task_context=task_context)

    def save_requirement(self, owner, research_id, command, *, task_context=None):
        return self.command(
            owner, "save_requirement", command, research_id, task_context=task_context
        )

    def remove_requirement(self, owner, research_id, requirement_id, command, *, task_context=None):
        return self.command(
            owner,
            "remove_requirement",
            command,
            research_id,
            requirement_id,
            task_context=task_context,
        )


    def propose_measurements(self, owner, research_id, command, *, task_context=None):
        return self.command(
            owner, "propose_measurements", command, research_id, task_context=task_context
        )

    def resolve_proposal(self, owner, research_id, proposal_id, command, *, task_context=None):
        return self.command(
            owner, "resolve_proposal", command, research_id, proposal_id, task_context=task_context
        )

    def save_trial_materials(self, owner, research_id, command, *, task_context=None):
        return self.command(
            owner, "save_trial_materials", command, research_id, task_context=task_context
        )

    def discard_trial(self, owner, research_id, command, *, task_context=None):
        return self.command(owner, "discard_trial", command, research_id, task_context=task_context)

    def apply_trial(self, record, action, body, *, readings=None):
        from grammosaic.research.materials import material_for, publish_materials

        current = record.payload.get("trial")
        if current is None or current["version"] != body["expected_trial_version"]:
            raise ConflictError("当前试验已改变或已丢弃，请重新读取。")
        value = None
        if action == "save_trial_materials":
            selected = {item["id"]: item for item in current["variables"]}
            if not set(body["item_ids"]) <= selected.keys():
                raise ConflictError("保存项目不在当前试验区")
            from copy import deepcopy

            registry = {item["id"]: item for item in record.payload["materials"]}
            values, origins = [], {}
            for identity in body["item_ids"]:
                item = deepcopy(selected[identity])
                source_id = item.get("source_material_id")
                source = registry.get(source_id or item["id"])
                # Capture a live selection once at the save boundary; working copies
                # already carry their exact adoption and never reread its latest value.
                if not item.get("adoption") and source:
                    item["adoption"] = source.get("adoption")
                if (
                    source
                    and not body["save_as_new"]
                    and item.get("adoption") != source.get("adoption")
                ):
                    raise ConflictError("材料已更新，请刷新后保存，或将当前尝试另存为材料。")
                material = material_for(
                    {
                        key: item.get(key)
                        for key in ("measurement", "name", "scope", "adoption", "included_codes")
                    },
                    identity=source["id"] if source and not body["save_as_new"] else None,
                )
                values.append(material)
                if item.get("adoption"):
                    origins[material["id"]] = item
            if len({value["id"] for value in values}) != len(values):
                raise ConflictError("不能同时用两个版本覆盖同一份材料。请分别另存。")
            self.validate_measurements(record, [item["measurement"] for item in values])
            publish_materials(record, values, readings=readings, origins=origins)
            current = deepcopy(current)
            for identity, material in zip(body["item_ids"], values, strict=True):
                item = next(item for item in current["variables"] if item["id"] == identity)
                item.update(source_material_id=material["id"], adoption=material["adoption"])
            value = current
        record.payload = {**record.payload, "trial": value}
        record.updated_at = now()
        return output(record)


    @staticmethod
    def choice_origin(session, task):
        """Attribute work to the executing task and the request it actually continued."""
        if task is None:
            return ChoiceOrigin(actor="user")
        from grammosaic.app.research.user_messages import bound_user_message

        message = bound_user_message(session, task)
        return ChoiceOrigin(
            actor="assistant",
            task_id=task.id,
            message_event_id=message.event_id if message else None,
        )

    @staticmethod
    def check_task(session, research_id, context, *, existing_run=False):
        if context is None:
            return
        task = session.get(TaskRow, context["task_id"])
        if (
            task is None
            or task.research_id != research_id
            or task.generation != context["generation"]
            or task.status != "running"
        ):
            raise StaleVersionError("助手任务已停止，不能继续修改研究。")
        if not existing_run:
            from grammosaic.research.task_admission import yield_if_queued

            # Preparation may have taken time after tool_started. Decide the
            # write against the question queue inside the actual transaction.
            yield_if_queued(session, task, during_write=True)
        from grammosaic.research.turn_changes import record_turn_changes

        record_turn_changes(session, task)
        return task
