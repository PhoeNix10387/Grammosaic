"""Native chart authoring reuses saved CSV records without executing analysis."""

from pydantic import Field, field_validator

from grammosaic.platform.contracts import Model
from grammosaic.research.code_views import (
    ChartMemberLink,
    SaveChart,
    ViewChart,
    ViewObject,
    save_chart,
)
from grammosaic.research.contributions import GROUP_INSTRUCTION, LanguageContributions
from grammosaic.research.key_comparisons import ComparisonRef, KeyComparison


class ChartLabel(Model):
    value: str
    label: str


class ChartGroupKey(Model):
    value: str = Field(description="Original value from the CSV group column.")
    key: str = Field(description="Stable category code, such as the original material value.")


class ContributionSettings(LanguageContributions):
    groups: list[ChartLabel] = Field(min_length=1, max_length=2, description=GROUP_INSTRUCTION)
    category_labels: list[ChartLabel] = Field(default_factory=list)

    @field_validator("groups", "category_labels")
    @classmethod
    def distinct(cls, values):
        if len({x.value for x in values}) != len(values):
            raise ValueError("Each original group or category needs a single label.")
        return values


class ChartSettings(ViewChart):
    # Native strict tools use explicit pairs; the saved chart keeps maps.
    category_labels: list[ChartLabel] = Field(default_factory=list)
    group_labels: list[ChartLabel] = Field(default_factory=list)
    group_keys: list[ChartGroupKey] = Field(default_factory=list)
    contributions: ContributionSettings | None = Field(
        default=None, description="Bind language weights to a plotted proportion or group contrast."
    )

    @field_validator(
        "member_links", mode="before", json_schema_input_type=list[ChartMemberLink] | None
    )
    @classmethod
    def default_members(cls, value):
        return [] if value is None else value

    @field_validator("color_namespace", mode="before", json_schema_input_type=str | None)
    @classmethod
    def default_namespace(cls, value):
        return "" if value is None else value

    @field_validator(
        "category_order",
        "group_order",
        "numerator_columns",
        "denominator_columns",
        mode="before",
        json_schema_input_type=list[str] | None,
    )
    @classmethod
    def default_order(cls, value):
        return [] if value is None else value

    @field_validator(
        "category_labels", "group_labels",
        mode="before", json_schema_input_type=list[ChartLabel] | None,
    )
    @classmethod
    def default_labels(cls, value):
        return [] if value is None else value

    @field_validator("group_keys", mode="before", json_schema_input_type=list[ChartGroupKey] | None)
    @classmethod
    def default_keys(cls, value):
        return [] if value is None else value

    @field_validator("show_legend", mode="before", json_schema_input_type=bool | None)
    @classmethod
    def default_legend(cls, value):
        return True if value is None else value


class ChartSave(SaveChart):
    run_id: str = Field(min_length=1)
    chart: ChartSettings

    @field_validator("description", mode="before", json_schema_input_type=str | None)
    @classmethod
    def default_description(cls, value):
        return "" if value is None else value

    @field_validator("primary", mode="before", json_schema_input_type=bool | None)
    @classmethod
    def default_primary(cls, value):
        return False if value is None else value

    @field_validator("selections", mode="before", json_schema_input_type=list[ViewObject] | None)
    @classmethod
    def default_selections(cls, value):
        return [] if value is None else value

    @field_validator(
        "key_comparisons", mode="before", json_schema_input_type=list[KeyComparison] | None
    )
    @classmethod
    def default_comparisons(cls, value):
        return [] if value is None else value

    @field_validator(
        "comparison_refs", mode="before", json_schema_input_type=list[ComparisonRef] | None
    )
    @classmethod
    def default_comparison_refs(cls, value):
        return [] if value is None else value


class ChartTools:
    def chart_save(self, ctx, args):
        task = {"task_id": ctx.task_id, "generation": ctx.task_generation} if ctx.task_id else None
        command = args.model_dump(exclude={"run_id"})
        for key in ("category_labels", "group_labels"):
            command["chart"][key] = {item.value: item.label for item in getattr(args.chart, key)}
        command["chart"]["group_keys"] = {item.value: item.key for item in args.chart.group_keys}
        if source := args.chart.contributions:
            for key in ("groups", "category_labels"):
                command["chart"]["contributions"][key] = {
                    item.value: item.label for item in getattr(source, key)
                }
        artifact = save_chart(
            self.service,
            ctx.owner,
            ctx.research_id,
            args.run_id,
            SaveChart.model_validate(command),
            task_context=task,
        )
        return {
            "value": {
                "artifact": artifact.model_dump(mode="json"),
                "reference": {
                    "kind": "code",
                    "run_id": args.run_id,
                    "artifact_name": artifact.name,
                },
                "record_target": {
                    "kind": "code",
                    "id": args.run_id,
                    "artifact_name": artifact.name,
                },
                "marks_read": {
                    "tool": "code.artifact",
                    "arguments": {"run_id": args.run_id, "name": artifact.name, "mark_query": ""},
                },
                "activity_source": {"kind": "code", "id": args.run_id},
                "read": {
                    "tool": "code.artifact",
                    "arguments": {"run_id": args.run_id, "name": artifact.name},
                },
            }
        }
