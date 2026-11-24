"""Read-only tools for the host's original owned preparation and plan review bridge."""

from grammosaic.app.preparations import review_contracts as host
from grammosaic.assistant.tools.handlers.wide_inclusion import INCLUSION_READS, WIDE_READS
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.errors import InvalidInputError, StaleVersionError


class SupportInput(host.SupportReviewRequest):
    plan_id: str
    preparation_job_id: str


PREPARATION_READS = WIDE_READS
FROZEN_REVIEW_READS = (
    PREPARATION_READS
    | INCLUSION_READS
    | {
        "analysis.support",
    }
)


class FrozenReviewTools:
    def review_preparation(self, ctx, *, plan=None, identity=None):
        """Use the frozen plan's original preparation, never the currently viewed one."""
        binding = plan.preparation if plan else None
        identity = identity or (binding.preparation_job_id if binding else None)
        if identity is None:
            identity = (ctx.research["view"].get("preparation") or {}).get("id")
        bridge = getattr(self.service, "frozen_reviews", None)
        preparations = getattr(bridge, "preparations", None) or self.preparations
        if not identity or preparations is None:
            raise ToolFailure("service_unavailable", "No owned original preparation is bound")
        saved = preparations.get(ctx.owner, ctx.research_id, identity)
        if binding and (
            saved.get("source_preparation_id") != binding.source_preparation_id
            or saved.get("preparation_id") != binding.preparation_id
            or saved.get("catalog_context_id") != binding.catalog_context_id
        ):
            raise StaleVersionError("原规格与保存准备的身份不同。")
        return saved

    def _review_call(
        self, ctx, args, method, request, output, *, identity=None, command=None, plan=None
    ):
        bridge = getattr(self.service, "frozen_reviews", None)
        if bridge is None:
            raise ToolFailure("service_unavailable", "Owned frozen-review host bridge unavailable")
        saved = self.review_preparation(
            ctx,
            plan=plan,
            identity=args.preparation_job_id if hasattr(args, "preparation_job_id") else None,
        )
        if args.expected_generation != saved["generation"]:
            raise StaleVersionError("保存准备的代次已变化。")
        if (
            args.source_preparation_id != saved.get("source_preparation_id")
            or args.preparation_id != saved.get("preparation_id")
            or getattr(args, "preparation_job_id", saved["id"]) != saved["id"]
        ):
            raise InvalidInputError(
                "Read arguments mix preparation identities. Copy the exact saved fields for "
                f"preparation_job_id={saved['id']}: "
                f"source_preparation_id={saved.get('source_preparation_id')}, "
                f"preparation_id={saved.get('preparation_id')}. "
                "A content ID is not a preparation job ID; null must match the saved value."
            )
        if command is None:
            command = request.model_validate(
                args.model_dump(exclude={"preparation_job_id", "plan_id", "input_job_id"}),
                strict=True,
            )
        value = getattr(bridge, method)(
            ctx.owner, ctx.research_id, identity or saved["id"], command
        )
        # Keep the complete HTTP-owned envelope and original M value unchanged.
        value = output.model_validate(value, strict=True)
        if value.preparation_job_id != saved["id"] or value.generation != args.expected_generation:
            raise StaleVersionError("宿主读取返回的准备身份或代次不匹配。")
        if method == "source_location" and value.location != args.location:
            raise StaleVersionError("宿主读取返回了不同的原位置。")
        if method == "contribution_sources" and (
            value.input_job_id != args.input_job_id or value.value.input_id != args.input_id
        ):
            raise StaleVersionError("宿主贡献来源返回了不同的输入。")
        return {"value": value.model_dump(mode="json")}

    def review_support(self, ctx, args):
        result = self._review_call(
            ctx,
            args,
            "support_review",
            host.SupportReviewRequest,
            host.OwnedSupportReview,
            identity=args.plan_id,
        )
        plan = result["value"]["plan"]
        if plan["id"] != args.plan_id or plan["revision"] != args.revision:
            raise StaleVersionError("预检返回不同的规格或方法。")
        if result["value"]["value"]["specification"] != plan["specification"]:
            raise StaleVersionError("预检返回的参数不是原保存规格。")
        return result
