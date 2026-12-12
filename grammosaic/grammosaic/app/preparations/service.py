"""Durable owner-scoped preparation with one bounded-memory local worker."""

import hashlib
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy import select, text

from research_data.source_catalog import MEASUREMENT_SOURCES

from grammosaic.app.preparations.contracts import PreparationOut, PrepareCurrentSelection
from grammosaic.app.storage import PreparationRow, ReceiptRecord
from grammosaic.data.measurements.derived import product_dependencies
from grammosaic.data.samples.frozen_review_types import PublicIssue
from grammosaic.errors import (
    AssetChangedError,
    AssetUnavailableError,
    ConflictError,
    GrammosaicError,
    NotFoundError,
)
from grammosaic.research.workspace import now

logger = logging.getLogger(__name__)


class PreparationService:
    def __init__(self, research, config, assets):
        self.research, self.database, self.config, self.assets = (
            research,
            research.database,
            config,
            assets,
        )
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="data-preparation")
        self.futures = {}
        self._lock = threading.RLock()

    def _owned(self, session, owner, research_id, identity):
        self.research.owned(session, owner, research_id)
        row = session.get(PreparationRow, identity)
        if row is None or row.owner_id != owner or row.research_id != research_id:
            raise NotFoundError
        return row

    def list(self, owner, research_id):
        with self.database.session() as session:
            self.research.owned(session, owner, research_id)
            return [
                row.payload
                for row in session.scalars(
                    select(PreparationRow)
                    .where(
                        PreparationRow.research_id == research_id, PreparationRow.owner_id == owner
                    )
                    .order_by(PreparationRow.payload["created_at"].as_string().desc())
                )
            ]

    def get(self, owner, research_id, identity):
        with self.database.session() as session:
            return self._owned(session, owner, research_id, identity).payload

    def create(self, owner, research_id, command):
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            result, created = self.create_in_session(session, owner, research_id, command)
            session.commit()
        if created:
            self.dispatch(result)
        return result

    def _source_assets(self, expected_id=None):
        foundation = self.research.exploration_assets()
        if expected_id is not None and foundation.id != expected_id:
            raise AssetChangedError("公共数据版本已变化，请重新查看后准备。")
        return foundation

    def dispatch(self, job):
        assets = self._source_assets(job["input"]["asset_id"])
        self.futures[job["id"]] = self.executor.submit(
            self._execute, job["id"], job["generation"], assets
        )

    def create_in_session(
        self, session, owner, research_id, command, *, request_digest=None, origin=None
    ):
        body = command.model_dump(mode="json")
        digest = (
            request_digest
            or hashlib.sha256(
                json.dumps(["prepare", research_id, body], sort_keys=True).encode()
            ).hexdigest()
        )
        research = self.research.owned(session, owner, research_id)
        receipt = session.get(ReceiptRecord, (owner, command.operation_id))
        if receipt:
            if receipt.request_hash != digest:
                raise ConflictError("Operation ID reused with different content")
            return receipt.result, False
        installed_assets = isinstance(command, PrepareCurrentSelection)
        from grammosaic.research.operation_basis import record_operation, resolve_basis

        basis = resolve_basis(session, research, command.operation_basis)
        if len(set(command.variables)) != len(command.variables):
            raise GrammosaicError("准备变量不能重复。")
        from grammosaic.research.transforms import saved_products

        all_products = saved_products(session, research_id)
        selected_products = {
            key: value for key, value in all_products.items() if key in command.variables
        }
        products = {}
        try:
            for product in selected_products.values():
                products.update(product_dependencies(product, all_products))
        except ValueError as error:
            raise ConflictError("加工产物的保存依赖不完整或内容不一致。") from error
        plan_id = command.workspace_plan_id if installed_assets else None
        workspace_plan = None
        if plan_id is not None:
            workspace_plan = next(
                (plan for plan in research.payload["plans"] if plan["id"] == plan_id), None
            )
            if workspace_plan is None:
                raise NotFoundError("研究方案不存在。")
            expected = {
                workspace_plan["definition"]["y_id"],
                *[term["variable_id"] for term in workspace_plan["definition"]["terms"]],
            }
            if expected != set(command.variables):
                raise ConflictError("准备变量与指定方案不一致。")
        from grammosaic.research.preparation_adoptions import preparation_materials

        materials = preparation_materials(
            research,
            command.variables,
            plan=workspace_plan,
            material_ids=command.material_ids,
        )
        measurements = [item["measurement"] for item in materials]
        self.research.validate_measurements(research, measurements)
        if command.response_variable_id not in command.variables:
            raise GrammosaicError(
                "准备需要语言 Y；语言 X 须属于同一原对象来源，其他来源需要明确对象映射。"
            )
        assets = self._source_assets(None if installed_assets else command.asset_id)
        try:
            anchor_ids = {
                identifier: products[identifier].original_variable_id
                if identifier in products
                else identifier
                for identifier in command.variables
            }
            from grammosaic.data.measurements.derived import uploaded_source_populations

            uploaded = uploaded_source_populations(products, command.variables)
            anchor_cards = {}
            for identifier in dict.fromkeys(anchor_ids.values()):
                saved = uploaded.get(identifier)
                definition = saved["definition"] if saved else assets.definition(identifier)
                domains = (
                    {r.object_key.split(":", 1)[0] for r in saved["rows"]}
                    if saved
                    else {definition.bindings[0].source.source}
                )
                if len(domains) != 1 or not domains.issubset(MEASUREMENT_SOURCES):
                    raise GrammosaicError("上传测量需对应同一明确的语言来源或社会集合。")
                domain = next(iter(domains))
                anchor_cards[identifier] = SimpleNamespace(
                    id=identifier,
                    database=domain,
                    object_kind=definition.object_kind,
                    uploaded=saved,
                )
            cards = [anchor_cards[anchor_ids[identifier]] for identifier in command.variables]
            if any(product.read_assets_id != assets.id for product in products.values()):
                raise ConflictError("加工产物与当前资料来源不一致，请使用对应的研究资料。")
            if any(
                product.definition.object_kind
                != (
                    "society"
                    if anchor_cards[product.original_variable_id].database == "dplace"
                    else "language"
                )
                for product in selected_products.values()
            ):
                raise ConflictError("加工测量对象类型与保存的原对象锚点不一致。")
        except KeyError as error:
            raise GrammosaicError("源变量不存在，请重新检查测量。") from error
        response_source = anchor_cards[anchor_ids[command.response_variable_id]].database
        if response_source not in {"grambank", "wals"} or any(
            anchor_cards[anchor_ids[identifier]].database not in {response_source, "dplace"}
            for identifier in command.variables
            if identifier != command.response_variable_id
        ):
            raise GrammosaicError(
                "准备需要语言 Y；语言 X 须属于同一原对象来源，其他来源需要明确对象映射。"
            )
        requires_social = (
            any(card.database == "dplace" for card in cards)
            or command.society_collection_id is not None
        )
        native = (
            {profile["collection_id"] for profile in assets.connections.profiles(response_source)}
            if requires_social
            else set()
        )
        compatible = set(native)
        for card in cards:
            if card.database == "dplace":
                if card.uploaded:
                    members = assets.connections.objects(
                        [r.object_key for r in card.uploaded["rows"]]
                    )
                    if {o["object_id"] for o in members} != {
                        r.object_key for r in card.uploaded["rows"]
                    }:
                        raise GrammosaicError("上传社会测量的原对象映射不存在。")
                    compatible.intersection_update({o["collection_id"] for o in members})
                else:
                    compatible.intersection_update(
                        assets.source_details(card.id)["society_collections"]
                    )
        collection = command.society_collection_id
        if collection is not None and collection not in compatible:
            raise GrammosaicError("请选择一个与变量一致的启用社会集合。")
        if collection is None and requires_social:
            if len(compatible) != 1:
                raise GrammosaicError("无法从所选变量确定唯一社会集合，请明确选择。")
            collection = next(iter(compatible))
        identity = str(uuid4())
        from grammosaic.research.material_scope import execution_scope
        from grammosaic.research.materials import derive_scope
        from grammosaic.research.preparation_adoptions import freeze_preparation

        scope = execution_scope(assets, derive_scope(materials))
        execution, definitions, interpretations = freeze_preparation(
            session,
            research,
            identity,
            materials,
            parameters={
                "scope": scope.model_dump(mode="json"),
                "response_variable_id": command.response_variable_id,
                "society_collection_id": collection,
                **({"plan_definition": workspace_plan["definition"]} if workspace_plan else {}),
            },
        )
        payload = PreparationOut(
            id=identity,
            research_id=research_id,
            status="queued",
            phase="Queued",
            generation=1,
            frozen_binding_state="not_prepared",
            created_at=now(),
            updated_at=now(),
            input={
                "operation_basis": basis if command.operation_basis is not None else None,
                "execution_input": execution.model_dump(mode="json"),
                "research_version": research.version,
                **(
                    {
                        "workspace_plan_id": plan_id,
                        "workspace_plan_version": workspace_plan["version"],
                    }
                    if workspace_plan
                    else {}
                ),
                "question": workspace_plan["question"]
                if workspace_plan
                else research.payload["question"],
                "measurements": measurements,
                "variables": command.variables,
                "response_variable_id": command.response_variable_id,
                "society_collection_id": collection,
                "request_intent": {
                    "mode": "automatic" if command.society_collection_id is None else "explicit",
                    "society_collection_id": command.society_collection_id,
                },
                "asset_id": assets.id,
                "area_catalog_id": None,
                "catalog_context_id": None,
            },
        ).model_dump(mode="json")
        session.add(
            PreparationRow(
                id=identity,
                research_id=research_id,
                owner_id=owner,
                status="queued",
                generation=1,
                payload=payload,
                binding={
                    "measurements": {
                        key: value.model_dump(mode="json") for key, value in definitions.items()
                    },
                    "interpretations": {
                        key: [v.model_dump(mode="json") for v in values]
                        for key, values in interpretations.items()
                    },
                    "products": {
                        key: product.model_dump(mode="json") for key, product in products.items()
                    },
                },
            )
        )
        session.add(
            ReceiptRecord(
                owner_id=owner,
                operation_id=command.operation_id,
                request_hash=digest,
                result=payload,
            )
        )
        record_operation(
            session,
            research,
            operation_id=command.operation_id,
            operation="preparation_requested",
            basis=basis,
            inputs=materials,
            outputs=[{"preparation_id": identity}],
            targets=[{"kind": "preparation", "id": identity}],
            origin=origin or {"actor": "user"},
            outcome="submitted",
        )
        return payload, True

    def _phase(self, identity, generation, phase, *, status="running", patch=None, binding=None):
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = session.get(PreparationRow, identity)
            if (
                row is None
                or row.generation != generation
                or row.status not in {"queued", "running"}
            ):
                return False
            row.status = status
            row.payload = {
                **row.payload,
                **(patch or {}),
                "status": status,
                "phase": phase,
                "updated_at": now(),
            }
            if binding is not None:
                row.binding = {**row.binding, **binding}
            session.commit()
        return True

    def _execute(self, identity, generation, assets):
        try:
            if not self._phase(identity, generation, "Reading source observations"):
                return
            with self.database.session() as session:
                command = session.get(PreparationRow, identity).payload["input"]
                binding = session.get(PreparationRow, identity).binding
                from grammosaic.data.exploration.types import TransformProduct

                products = {
                    key: TransformProduct.model_validate(value)
                    for key, value in binding.get("products", {}).items()
                }
            root = self.config.runtime_root / "preparations" / identity
            from grammosaic.data.samples.analysis_wide import write_analysis_wide
            from grammosaic.data.samples.frozen_review import FrozenPreparationReader

            def stopped():
                with self.database.session() as session:
                    # This runs for every source observation. The binding can contain
                    # large saved measurements; stopping needs only these two scalars.
                    state = session.execute(
                        select(PreparationRow.generation, PreparationRow.status).where(
                            PreparationRow.id == identity
                        )
                    ).one_or_none()
                    return (
                        state is None or state.generation != generation or state.status != "running"
                    )

            common = dict(
                response_variable_id=command["response_variable_id"],
                society_collection_id=command["society_collection_id"],
                products=products,
                measurements=binding["measurements"],
                interpretations=binding["interpretations"],
                execution_input=command["execution_input"],
                stop_requested=stopped,
            )
            from grammosaic.data.samples.foundation_preparation import prepare_foundation_wide

            header, table, catalog = prepare_foundation_wide(
                assets, command["variables"], context_directory=root / "context", **common
            )
            if not self._phase(identity, generation, "Saving analysis table"):
                return
            write_analysis_wide(header, table, root / "ordinary", stop_requested=stopped)
            reader = FrozenPreparationReader.open(
                root / "ordinary",
                catalog.directory,
                expected_preparation_id=header.id,
                request_intent=command.get("request_intent"),
            )
            frozen_binding = reader.binding()
            committed = self._phase(
                identity,
                generation,
                "Ready",
                status="ready",
                patch={
                    "source_preparation_id": header.id,
                    "preparation_id": header.id,
                    "ordinary_version": header.version,
                    "population_id": header.population_id,
                    "matching_id": header.matching_id,
                    "catalog_context_id": header.catalog_context_id,
                    "frozen_binding": frozen_binding.model_dump(mode="json"),
                    "frozen_binding_state": frozen_binding.state,
                },
                binding={
                    "ordinary": str((root / "ordinary").relative_to(self.config.runtime_root)),
                    "catalog": str(
                        catalog.directory.resolve().relative_to(self.config.runtime_root.resolve())
                    ),
                },
            )
            if committed and hasattr(self.research, "actions"):
                from grammosaic.app.research.initial_analysis import resume

                resume(self.research.actions, identity, generation)
                from grammosaic.app.relationships.comparison import resume_common_sample

                resume_common_sample(self.research.actions, identity, generation)
        except Exception as error:
            logger.exception("Source preparation failed (%s)", identity)
            public_issues = self._public_failure(error)
            self._phase(
                identity,
                generation,
                "Failed",
                status="failed",
                patch={
                    "error": "数据准备失败；已保留输入与完成阶段，请检查公开原因或后台记录。",
                    "public_issues": [issue.model_dump(mode="json") for issue in public_issues],
                },
            )

        if hasattr(self.research, "actions"):
            from grammosaic.research.delegations import feedback

            feedback(self.research, "preparation", identity, generation)

    @staticmethod
    def _public_failure(error):
        """Preserve typed safe facts; unstructured exceptions do not define scientific reasons."""
        if isinstance(error, AssetChangedError):
            code, message = "data_asset_changed", "准备依赖或冻结资产已变化。"
        elif isinstance(error, AssetUnavailableError):
            code, message = "data_asset_unavailable", "准备需要的已安装资源尚不可用。"
        elif isinstance(error, ConflictError):
            code, message = "preparation_conflict", "准备状态或冻结身份不匹配。"
        elif type(error) is GrammosaicError:
            return [
                PublicIssue(
                    code="preparation_refused",
                    stage="source_preparation",
                    category="method",
                    message="准备请求被拒绝，请检查所选测量与准备条件。",
                    unit="preparation",
                    reference="owned_preparation",
                    responsibility="researcher",
                )
            ]
        else:
            return []
        return [
            PublicIssue(
                code=code,
                stage="source_preparation",
                category="binding",
                message=message,
                unit="preparation",
                reference="owned_preparation",
                responsibility="host",
            )
        ]

    def _path(self, binding, name):
        if name not in binding:
            raise NotFoundError("此历史准备没有保存该产物。")
        path = (self.config.runtime_root / binding[name]).resolve()
        if not path.is_relative_to(self.config.runtime_root.resolve()):
            raise AssetChangedError("冻结保存位置无效。")
        return path

    def stop(self, owner, research_id, identity, command):
        body = command.model_dump()
        digest = hashlib.sha256(
            json.dumps(["stop-preparation", identity, body], sort_keys=True).encode()
        ).hexdigest()
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = self._owned(session, owner, research_id, identity)
            background_overview = row.binding.get("preparation_overview_origin")
            receipt = session.get(ReceiptRecord, (owner, command.operation_id))
            if receipt:
                if receipt.request_hash != digest:
                    raise ConflictError("Operation ID reused with different content")
                return receipt.result
            value = self.stop_in_session(session, owner, research_id, identity, command)
            session.add(
                ReceiptRecord(
                    owner_id=owner,
                    operation_id=command.operation_id,
                    request_hash=digest,
                    result=value,
                )
            )
            session.commit()
        if hasattr(self.research, "actions"):
            from grammosaic.research.preparation_delivery import dispatch

            dispatch(self.research, owner, research_id)
            if background_overview:
                from grammosaic.research.background_work import deliver

                deliver(self.research, owner, research_id)
        return value

    def stop_in_session(self, session, owner, research_id, identity, command):
        row = self._owned(session, owner, research_id, identity)
        if row.generation != command.expected_generation:
            raise ConflictError("Preparation generation changed")
        if hasattr(self.research, "actions"):
            from grammosaic.app.research.initial_analysis import stop

            stop(self.research.actions, session, row, command.operation_id)
            from grammosaic.app.relationships.comparison import stop_common_sample

            stop_common_sample(self.research.actions, session, row, command.operation_id)
        if row.status in {"queued", "running"}:
            row.generation += 1
            row.status = "stopped"
            row.payload = {
                **row.payload,
                "status": "stopped",
                "phase": "Stopped",
                "generation": row.generation,
                "updated_at": now(),
            }
        from grammosaic.research.delegations import stop_for_job

        stop_for_job(session, self.research, row)
        return row.payload

    def recover(self):
        with self.database.session() as session:
            for row in session.scalars(
                select(PreparationRow).where(PreparationRow.status.in_(("queued", "running")))
            ):
                row.status = "interrupted"
                row.generation += 1
                row.payload = {
                    **row.payload,
                    "status": "interrupted",
                    "phase": "Interrupted",
                    "generation": row.generation,
                    "updated_at": now(),
                    "error": "服务重启中断准备；不会自动重放，请明确重新准备。",
                }
                from grammosaic.research.delegations import stop_for_job

                stop_for_job(session, self.research, row, status="interrupted")
            for row in session.scalars(
                select(PreparationRow).where(
                    PreparationRow.status == "ready",
                    PreparationRow.binding["common_sample"]["fixed_observations"]
                    .as_boolean()
                    .is_(True),
                )
            ):
                if not (
                    row.payload.get("analysis_input_job_id")
                    or row.payload.get("analysis_error")
                    or row.payload.get("analysis_stopped")
                ):
                    row.payload = {
                        **row.payload,
                        "analysis_error": "服务重启中断共同观察冻结，请重新提交方案。",
                    }
            session.commit()

    def close(self):
        self.executor.shutdown(wait=True, cancel_futures=True)
        self.assets.close()
