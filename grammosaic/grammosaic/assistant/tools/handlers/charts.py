"""Native chart authoring reuses saved CSV records without executing analysis."""

from pydantic import Field

from grammosaic.platform.contracts import Model
from grammosaic.research.code_views import SaveChart, ViewChart, save_chart


class ChartLabel(Model):
    value: str
    label: str


class ChartGroupKey(Model):
    value: str = Field(description="Original value from the CSV group column.")
    key: str = Field(description="Stable category code, such as the original material value.")


class ChartSettings(ViewChart):
    # Native strict tools use explicit pairs; the saved chart keeps maps.
    category_labels: list[ChartLabel] = Field(default_factory=list)
    group_labels: list[ChartLabel] = Field(default_factory=list)
    group_keys: list[ChartGroupKey] = Field(default_factory=list)


class ChartSave(SaveChart):
    run_id: str = Field(min_length=1)
    chart: ChartSettings


class ChartTools:
    def chart_save(self, ctx, args):
        task = {"task_id": ctx.task_id, "generation": ctx.task_generation} if ctx.task_id else None
        command = args.model_dump(exclude={"run_id"})
        for key in ("category_labels", "group_labels"):
            command["chart"][key] = {item.value: item.label for item in getattr(args.chart, key)}
        command["chart"]["group_keys"] = {item.value: item.key for item in args.chart.group_keys}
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
