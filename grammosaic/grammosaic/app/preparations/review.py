"""Account-owned adapter for data/modeling's immutable review algorithms."""

import sqlite3
from copy import deepcopy
from pathlib import Path

from grammosaic.app.preparations import review_contracts as contracts
from grammosaic.app.storage import RelationshipRevisionRow
from grammosaic.data.measurements.store import content_reference
from grammosaic.data.samples.frozen_review import FrozenPreparationReader, pointer_part
from grammosaic.data.samples.frozen_review_types import FrozenBinding, PublicIssue
from grammosaic.data.samples.measurement_metadata import numeric_measurement
from grammosaic.errors import (
    AssetChangedError,
    AssetUnavailableError,
    ConflictError,
    GrammosaicError,
    StaleVersionError,
)
from grammosaic.modeling.methods.additive_service import review_support


class FrozenAccessError(GrammosaicError):
    """Stable public reasons; underlying exceptions stay on the server."""

    def __init__(self, code, *, status_code=409, issues=None):
        self.code, self.status_code = code, status_code
        query_error = code == "invalid_frozen_query"
        self.issues = issues or [
            PublicIssue(
                code=code,
                stage="frozen_query" if query_error else "owned_frozen_read",
                category="context" if query_error else "binding",
                message="筛选、游标或来源位置无效，请检查读取请求。"
                if query_error
                else "冻结身份、状态或资源不匹配，请检查原准备。",
                unit="query" if query_error else "preparation",
                reference="owned_frozen_query" if query_error else "owned_preparation",
                responsibility="researcher" if query_error else "host",
            )
        ]
        super().__init__("冻结读取未完成，请检查返回的原因。")


class FrozenReviewService:
    def __init__(self, preparations, relationships):
        self.preparations, self.relationships = preparations, relationships
        self.database = preparations.database

    @staticmethod
    def _snapshot(row):
        return deepcopy((row.status, row.generation, row.payload, row.binding))

    def _before(self, owner, research_id, identity, command):
        # Check permission before validating any content identity or accessing files.
        with self.database.session() as session:
            row = self.preparations._owned(session, owner, research_id, identity)
            self._requested(row, command)
            return self._snapshot(row)

    @staticmethod
    def _requested(row, command):
        if (
            row.payload.get("status") != row.status
            or row.payload.get("generation") != row.generation
        ):
            raise FrozenAccessError("preparation_state_conflict")
        if row.status != "ready":
            raise FrozenAccessError("preparation_not_ready")
        if row.generation != command.expected_generation:
            raise FrozenAccessError("preparation_generation_changed")
        if row.payload.get("source_preparation_id") != command.source_preparation_id or (
            command.preparation_id is not None
            and row.payload.get("preparation_id") != command.preparation_id
        ):
            raise FrozenAccessError("preparation_identity_conflict")

    def _unchanged(self, session, owner, research_id, identity, snapshot):
        row = self.preparations._owned(session, owner, research_id, identity)
        if self._snapshot(row) != snapshot:
            raise FrozenAccessError("preparation_changed_during_read")
        return row

    def _after(self, owner, research_id, identity, snapshot):
        with self.database.session() as session:
            self._unchanged(session, owner, research_id, identity, snapshot)

    @staticmethod
    def _domain(action, *, invalid_query=False):
        try:
            return action()
        except AssetChangedError as error:
            raise FrozenAccessError("frozen_asset_changed") from error
        except AssetUnavailableError as error:
            raise FrozenAccessError("frozen_asset_unavailable", status_code=503) from error
        except ConflictError as error:
            raise FrozenAccessError("preparation_identity_conflict") from error
        except sqlite3.Error as error:
            raise FrozenAccessError("frozen_asset_changed") from error
        except (ValueError, OSError, KeyError, TypeError, IndexError) as error:
            raise FrozenAccessError(
                "invalid_frozen_query" if invalid_query else "frozen_asset_changed",
                status_code=422 if invalid_query else 409,
            ) from error

    def _open(self, snapshot):
        _, _, payload, paths = snapshot

        def open_reader():
            # Only the row's original catalog directory is used. No current pointer fallback.
            catalog = Path(paths["catalog"]) if paths.get("catalog") else None
            reader = FrozenPreparationReader.open(
                self.preparations._path(paths, "ordinary"),
                catalog,
                expected_preparation_id=payload["source_preparation_id"],
                request_intent=payload["input"].get("request_intent"),
            )
            binding = reader.binding()
            for field in (
                "source_preparation_id",
                "population_id",
                "matching_id",
                "catalog_context_id",
            ):
                if payload.get(field) is not None and payload[field] != getattr(binding, field):
                    raise ValueError("Frozen content differs from owned binding")
            if payload.get("frozen_binding") is not None:
                saved = FrozenBinding.model_validate(payload["frozen_binding"])
                if saved != binding:
                    raise ValueError("Recorded frozen facts changed")
            return reader

        return self._domain(open_reader)

    @staticmethod
    def _envelope(identity, snapshot):
        return {"preparation_job_id": identity, "generation": snapshot[1]}

    def _read(self, owner, research_id, identity, command, action, output, *, invalid_query=False):
        snapshot = self._before(owner, research_id, identity, command)
        reader = self._open(snapshot)
        try:
            value = self._domain(lambda: action(reader), invalid_query=invalid_query)
        except FrozenAccessError:
            # A changed file is a binding failure even when a bad query was also supplied.
            self._domain(reader.check)
            self._after(owner, research_id, identity, snapshot)
            raise
        self._domain(reader.check)
        self._after(owner, research_id, identity, snapshot)
        return output(**self._envelope(identity, snapshot), value=value)

    def binding(self, owner, research_id, identity, command):
        return self._read(
            owner, research_id, identity, command, lambda r: r.binding(), contracts.OwnedBinding
        )

    def options(self, owner, research_id, identity, command):
        def output(reader):
            value = reader.options(command.variable_ids)
            measurements = []
            for variable in reader.source.variables:
                if variable.description.id in command.variable_ids:
                    location = reader.location(
                        f"/measurements/{pointer_part(variable.description.id)}"
                    )
                    measurements.append(
                        contracts.FrozenMeasurementOption(
                            variable_id=variable.description.id,
                            source=location,
                            variable=reader.read_location(location),
                            measurement_ref=content_reference(variable.description),
                            interpretations=variable.interpretations,
                            interpretation_refs=[
                                content_reference(value) for value in variable.interpretations
                            ],
                            numeric=numeric_measurement(
                                variable.description, variable.interpretations
                            ),
                        )
                    )
            return value, measurements

        return self._read(
            owner,
            research_id,
            identity,
            command,
            output,
            lambda value, **fields: contracts.OwnedOptions(
                **fields, value=value[0], measurements=value[1]
            ),
            invalid_query=True,
        )

    def bind_design(self, owner, research_id, identity, command):
        from grammosaic.app.relationships.design import bind_design

        original = self.options(
            owner,
            research_id,
            identity,
            contracts.OptionsRequest(
                **command.model_dump(exclude={"design"}),
                variable_ids=[
                    command.design.y_id,
                    *[term.variable_id for term in command.design.terms],
                ],
            ),
        )
        try:
            specification = bind_design(command.design, original)
        except ValueError as error:
            # Design validation explains a correctable scientific choice, not a
            # file/read failure. Keep its reason available to the researcher and loop.
            raise FrozenAccessError(
                "invalid_frozen_query",
                status_code=422,
                issues=[
                    PublicIssue(
                        code="invalid_model_design",
                        stage="model_design",
                        category="method",
                        message=str(error),
                        unit="query",
                        reference="owned_frozen_query",
                        responsibility="researcher",
                    )
                ],
            ) from error
        preparation = self._domain(
            lambda: contracts.PreparationBinding(
                preparation_job_id=identity,
                preparation_id=original.value.binding.source_preparation_id,
                source_preparation_id=original.value.binding.source_preparation_id,
                catalog_context_id=original.value.binding.catalog_context_id,
            )
        )
        with self.database.session() as session:
            row = self.relationships._preparation(
                session, owner, research_id, preparation, specification
            )
            if row.generation != original.generation:
                raise StaleVersionError("数据准备已变化。")
        return contracts.OwnedBoundDesign(
            **original.model_dump(exclude={"value", "measurements"}),
            preparation=preparation,
            design=command.design,
            specification=specification,
        )

    def source_location(self, owner, research_id, identity, command):
        return self._read(
            owner,
            research_id,
            identity,
            command,
            lambda r: r.read_location(command.location),
            lambda **fields: contracts.OwnedSourceLocation(location=command.location, **fields),
            invalid_query=True,
        )

    @staticmethod
    def _plan_preparation(plan, command):
        binding = plan["preparation"]
        if binding["source_preparation_id"] != command.source_preparation_id or (
            command.preparation_id is not None
            and binding["preparation_id"] != command.preparation_id
        ):
            raise FrozenAccessError("plan_preparation_conflict")
        return binding["preparation_job_id"]

    @staticmethod
    def _require_plan_binding(plan, snapshot):
        expected = plan["preparation"]
        payload = snapshot[2]
        # _open has already matched the reader's catalog to this owned payload.
        if any(
            payload.get(field) != expected[field]
            for field in ("source_preparation_id", "preparation_id", "catalog_context_id")
        ):
            raise FrozenAccessError("plan_preparation_conflict")

    def support_review(self, owner, research_id, plan_id, command):
        plan = deepcopy(self.relationships.plan(owner, research_id, plan_id, command.revision))
        identity = self._plan_preparation(plan, command)
        snapshot = self._before(owner, research_id, identity, command)
        reader = self._open(snapshot)
        self._require_plan_binding(plan, snapshot)
        value = self._domain(lambda: review_support(reader, plan["specification"]))
        self._domain(reader.check)
        self._after(owner, research_id, identity, snapshot)
        with self.database.session() as session:
            _, current = self.relationships._plan(session, owner, research_id, plan_id)
            # Read the original saved revision again: a concurrent current revision is allowed.
            saved = session.get(RelationshipRevisionRow, (plan_id, command.revision))
            if (
                saved is None
                or contracts.PlanOut.model_validate(saved.payload).model_dump(mode="json") != plan
            ):
                raise FrozenAccessError("plan_changed_during_read")
            return contracts.OwnedSupportReview(
                **self._envelope(identity, snapshot),
                plan=plan,
                value=value,
                current_specification_matches=current.revision == command.revision,
            )
