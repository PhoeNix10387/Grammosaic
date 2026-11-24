"""Saved material operations independent of the researcher's current UI trial."""

from pydantic import Field

from grammosaic.research.objects import (
    ScopeMaterials,
    SelectMaterialCategories,
    SelectMaterialReductionComponents,
    TransformMaterials,
)


class MaterialReductionSelect(SelectMaterialReductionComponents):
    calculation_id: str = Field(min_length=1)


class MaterialsTools:
    def material_transform(self, ctx, args: TransformMaterials):
        result = self._workspace_write(ctx, "transform_materials", args)
        return result

    def material_scope(self, ctx, args: ScopeMaterials):
        result = self._workspace_write(ctx, "scope_materials", args)
        return result

    def material_categories(self, ctx, args: SelectMaterialCategories):
        result = self._workspace_write(ctx, "select_material_categories", args)
        result["value"]["effect"] = (
            "Saved material category eligibility; samples have not been recomputed "
            "and scientific judgments have not been revised."
        )
        return result

    def material_reduction_select(self, ctx, args: MaterialReductionSelect):
        command = SelectMaterialReductionComponents.model_validate(
            args.model_dump(exclude={"calculation_id"})
        )
        result = self._workspace_write(
            ctx, "select_material_reduction_components", args.calculation_id, command
        )
        return result
