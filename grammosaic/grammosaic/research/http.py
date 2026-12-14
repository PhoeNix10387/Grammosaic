"""Direct research operations used by the workbench."""

from typing import Annotated, Literal

from fastapi import Depends

from grammosaic.app.preparations.contracts import PreparationOut
from grammosaic.app.relationships.comparison import CommonSampleStartOut, StartCommonSample
from grammosaic.app.relationships.contracts import JobOut, PlanOut
from grammosaic.app.research.contracts import ResearchOut
from grammosaic.data.exploration import ExplorationResult
from grammosaic.data.exploration.sample_comparison import SampleComparison
from grammosaic.data.exploration.types import ReductionFit, TransformComparison, TransformProduct
from grammosaic.platform.contracts import Model
from grammosaic.research import inquiry, judgment_decisions, judgment_evolution
from grammosaic.research.judgment_state import DecideJudgment, JudgmentReading, QuestionChange
from grammosaic.research.activities import Activity, AssociateSources, HistoryOverview, SaveActivity
from grammosaic.research.analyses import ResearchAnalysis, SaveAnalysis
from grammosaic.research.choices import (
    ProposalOut,
    ProposeMeasurements,
    ProposePlan,
    RemoveRequirement,
    ResolveProposal,
    SaveRequirement,
)
from grammosaic.research.common_samples import CommonSampleRead, CommonSampleView, read_sample
from grammosaic.research.comparison_delivery import CommonSampleReading, read_common_sample
from grammosaic.research.data_connections import ConnectionQuery, read_connections
from grammosaic.research.pairing_review import PairingReview, read_pairing
from grammosaic.research.pairing_scenarios import PairingScenarioEvaluate, evaluate_scenario
from grammosaic.research.delegations import StartResearchDelegation, start_research
from grammosaic.research.delivery import ReportDelivery
from grammosaic.research.evidence_trace import EvidenceTrace, read_trace
from grammosaic.research.objects import RecordTarget
from grammosaic.research.web_readings import WebDocument, web_documents
from grammosaic.research.history_reading import ActivityWorkCatalog, HistoryReading, activity_work
from grammosaic.research.history_turns import HistoryTurns, read_turns
from grammosaic.research.material_scope import MaterialScopeOptions, research_scope_options
from grammosaic.research.measurement_interpretations import (
    MeasurementReading,
    SaveMeasurementInterpretation,
    SourceMeasurementReading,
)
from grammosaic.research.objects import (
    AddBagVariables,
    CompileWorkspacePlan,
    DiscardResearchTrial,
    ExcludeResearchObject,
    Material,
    Operation,
    PrepareWorkspacePlan,
    ReductionSummary,
    RenameMaterial,
    ResearchExplorationQuery,
    ResearchTrial,
    SaveExploration,
    SaveResearchGoal,
    SaveTrialMaterials,
    SaveWorkspacePlan,
    ScopeMaterials,
    SelectMaterialCategories,
    SelectMaterialReductionComponents,
    StartWorkspacePlan,
    TransformMaterials,
    TransformSummary,
    WorkspacePlan,
)
from grammosaic.research.path import ResearchPath
from grammosaic.research.record_views import ResearchFinding


class CompareExplorationSamples(Model):
    left: ResearchExplorationQuery
    right: ResearchExplorationQuery


class WorkspacePlanStartOut(Model):
    preparation: PreparationOut
    plan: PlanOut | None = None
    job: JobOut | None = None


class SavedTransformOut(Model):
    product: TransformSummary
    material: Material


class SavedReductionOut(Model):
    reduction: ReductionSummary


class ScopedMaterialsOut(Model):
    materials: list[Material]


class ReductionMaterialsOut(Model):
    reduction_id: str
    products: list[TransformSummary]
    materials: list[Material]


def install_routes(app, research, user):
    CurrentUser = Annotated[object, Depends(user)]
    base = "/api/researches/{research_id}"

    @app.get(base + "/evidence/web-readings", response_model=list[WebDocument])
    def web_readings(research_id: str, current: CurrentUser, task_id: str | None = None):
        return web_documents(research, current.id, research_id, task_id)

    @app.post(base + "/evidence/trace", response_model=EvidenceTrace)
    def trace_evidence(research_id: str, body: RecordTarget, current: CurrentUser):
        return read_trace(research, current.id, research_id, body)

    @app.post(base + "/data-connections/read")
    def data_connections(research_id: str, body: ConnectionQuery, current: CurrentUser):
        research.get(current.id, research_id)
        return read_connections(research, body, owner=current.id, research_id=research_id)

    @app.get("/api/measurements/{identifier}", response_model=SourceMeasurementReading)
    def source_measurement_reading(identifier: str, current: CurrentUser):
        return research.source_measurement_reading(identifier)

    @app.get("/api/measurements/{identifier}/source")
    def source_measurement_details(
        identifier: str,
        current: CurrentUser,
        document_id: str | None = None,
        section_id: str | None = None,
        include_codes: bool = False,
    ):
        return research.source_measurement_details(
            identifier,
            document_id=document_id,
            section_id=section_id,
            include_codes=include_codes,
        )

    from grammosaic.research import analyses
    from grammosaic.research.memory_contracts import MemoryEntry
    from grammosaic.research.records import SaveResearchRecord

    @app.get(base + "/delivery", response_model=ReportDelivery | None)
    def research_delivery(research_id: str, current: CurrentUser):
        from grammosaic.research.delivery import read

        return read(research, current.id, research_id)

    @app.get(base + "/records", response_model=list[ResearchFinding])
    def research_findings(
        research_id: str,
        target_kind: Literal["result", "visualization"],
        target_id: str,
        current: CurrentUser,
    ):
        from grammosaic.research.record_views import read_findings

        return read_findings(research, current.id, research_id, target_kind, target_id)

    @app.get(base + "/records/{record_id}", response_model=MemoryEntry)
    def read_research_record(research_id: str, record_id: str, current: CurrentUser):
        from grammosaic.research.records import read

        return read(research, current.id, research_id, record_id)

    @app.post(base + "/records", response_model=MemoryEntry)
    def save_research_record(research_id: str, body: SaveResearchRecord, current: CurrentUser):
        from grammosaic.research.records import save

        return save(research, current.id, research_id, body)

    @app.get(base + "/path", response_model=ResearchPath)
    def research_path(research_id: str, current: CurrentUser):
        from grammosaic.research.path import read

        return read(research, current.id, research_id)

    @app.get(base + "/activities", response_model=HistoryOverview)
    def history_activities(
        research_id: str,
        current: CurrentUser,
        activity_id: str | None = None,
        offset: int = 0,
        limit: int = 100,
        ungrouped: bool = False,
    ):
        from grammosaic.research.activities import read

        return read(
            research,
            current.id,
            research_id,
            activity_id,
            offset=offset,
            limit=limit,
            ungrouped=ungrouped,
        )

    @app.get(base + "/history/work", response_model=ActivityWorkCatalog)
    def activity_work_catalog(research_id: str, current: CurrentUser):
        return activity_work(research, current.id, research_id)

    @app.get(base + "/history", response_model=HistoryReading)
    def research_history(
        research_id: str,
        current: CurrentUser,
        activity_id: str | None = None,
        query: str | None = None,
        after: str | None = None,
        before: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ):
        from grammosaic.research.history_reading import read

        return read(
            research,
            current.id,
            research_id,
            activity_id=activity_id,
            query=query,
            after=after,
            before=before,
            offset=offset,
            limit=limit,
        )

    @app.get(base + "/history/turns", response_model=HistoryTurns, response_model_exclude_none=True)
    def research_history_turns(
        research_id: str, current: CurrentUser, query: str | None = None,
        after: str | None = None, before: str | None = None, offset: int = 0, limit: int = 30,
    ):
        return read_turns(
            research, current.id, research_id, query=query,
            after=after, before=before, offset=offset, limit=limit,
        )

    @app.get(base + "/history/messages/{event_id}")
    def research_history_message(research_id: str, event_id: int, current: CurrentUser):
        from grammosaic.research.history_reading import read_message

        return read_message(research, current.id, research_id, event_id)

    @app.post(base + "/activities", response_model=Activity)
    def save_history_activity(research_id: str, body: SaveActivity, current: CurrentUser):
        from grammosaic.research.activities import save

        return save(research, current.id, research_id, body)

    @app.post(base + "/activities/sources", response_model=HistoryOverview)
    def associate_history_sources(research_id: str, body: AssociateSources, current: CurrentUser):
        from grammosaic.research.activities import associate

        return associate(research, current.id, research_id, body)

    @app.get(base + "/activities/sources/{kind}/{source_id:path}")
    def read_history_source(research_id: str, kind: str, source_id: str, current: CurrentUser):
        from grammosaic.research.activities import read_source

        return read_source(research, current.id, research_id, kind, source_id)

    @app.get(base + "/inquiry/{question_id}/judgments", response_model=JudgmentReading)
    def question_judgments(research_id: str, question_id: str, current: CurrentUser,
                           mode: judgment_evolution.Mode = "current"):
        return judgment_evolution.read(research, current.id, research_id, question_id, mode)

    @app.post(base + "/judgments", response_model=QuestionChange)
    def decide_judgment(research_id: str, body: DecideJudgment, current: CurrentUser):
        return judgment_decisions.save(research, current.id, research_id, body)

    @app.post(base + "/inquiry", response_model=inquiry.InquiryItem)
    def save_inquiry(research_id: str, body: inquiry.SaveInquiry, current: CurrentUser):
        return inquiry.save(research, current.id, research_id, body)

    @app.get(base + "/inquiry/{subject_id}/versions", response_model=list[inquiry.InquiryItem])
    def inquiry_versions(research_id: str, subject_id: str, current: CurrentUser):
        return inquiry.versions(research, current.id, research_id, subject_id)

    @app.get(base + "/analyses", response_model=list[ResearchAnalysis])
    def list_analyses(research_id: str, current: CurrentUser):
        return research.get(current.id, research_id).get("analyses", [])

    @app.get(base + "/analyses/{analysis_id}", response_model=ResearchAnalysis)
    def read_analysis(research_id: str, analysis_id: str, current: CurrentUser):
        with research.database.session() as session:
            return analyses.get(research.owned(session, current.id, research_id), analysis_id)

    @app.post(base + "/analyses", response_model=ResearchAnalysis)
    def create_analysis(research_id: str, body: SaveAnalysis, current: CurrentUser):
        return analyses.save(research, current.id, research_id, body)

    @app.patch(base + "/analyses/{analysis_id}", response_model=ResearchAnalysis)
    def save_analysis(research_id: str, analysis_id: str, body: SaveAnalysis, current: CurrentUser):
        return analyses.save(research, current.id, research_id, body, analysis_id)

    from grammosaic.data.exploration.types import ExplorationObservation
    from grammosaic.research.visualizations import (
        CreateVisualization,
        Visualization,
        VisualizationDrawing,
        VisualizationSummary,
        create,
        drawing,
        list_visualizations,
        observation_details,
        read,
    )

    @app.post(base + "/visualizations", response_model=Visualization)
    def create_visualization(research_id: str, body: CreateVisualization, current: CurrentUser):
        return create(research, current.id, research_id, body)

    @app.get(base + "/visualizations", response_model=list[VisualizationSummary])
    def visualizations(research_id: str, current: CurrentUser):
        return list_visualizations(research, current.id, research_id)

    @app.get(base + "/visualizations/{visualization_id}", response_model=VisualizationDrawing)
    def visualization(research_id: str, visualization_id: str, current: CurrentUser):
        return drawing(read(research, current.id, research_id, visualization_id))

    @app.get(
        base + "/visualizations/{visualization_id}/observations",
        response_model=list[ExplorationObservation],
    )
    def visualization_observations(
        research_id: str, visualization_id: str, object_key: str, current: CurrentUser
    ):
        return observation_details(research, current.id, research_id, visualization_id, object_key)

    @app.post(base + "/goal", response_model=ResearchOut)
    def save_goal(research_id: str, body: SaveResearchGoal, current: CurrentUser):
        return research.save_goal(current.id, research_id, body)

    @app.post(base + "/delegations", response_model=ResearchOut)
    def start_delegation(research_id: str, body: StartResearchDelegation, current: CurrentUser):
        return start_research(research, current.id, research_id, body)

    @app.get(base + "/material-scope-options", response_model=MaterialScopeOptions)
    def material_scope_options(research_id: str, current: CurrentUser):
        research.get(current.id, research_id)
        return research_scope_options(research)

    @app.post(base + "/delegations/{delegation_id}/stop", response_model=ResearchOut)
    def stop_delegation(
        research_id: str, delegation_id: str, body: Operation, current: CurrentUser
    ):
        from grammosaic.research.delegations import control

        return control(research, current.id, research_id, delegation_id, body)

    @app.post(base + "/delegations/{delegation_id}/resume", response_model=ResearchOut)
    def resume_delegation(
        research_id: str, delegation_id: str, body: Operation, current: CurrentUser
    ):
        from grammosaic.research.delegations import control

        return control(research, current.id, research_id, delegation_id, body, resume=True)

    @app.post(base + "/requirements", response_model=ResearchOut)
    def save_requirement(research_id: str, body: SaveRequirement, current: CurrentUser):
        return research.save_requirement(current.id, research_id, body)

    @app.post(base + "/requirements/{requirement_id}/remove", response_model=ResearchOut)
    def remove_requirement(
        research_id: str, requirement_id: str, body: RemoveRequirement, current: CurrentUser
    ):
        return research.remove_requirement(current.id, research_id, requirement_id, body)

    @app.get(base + "/proposals", response_model=list[ProposalOut])
    def proposals(research_id: str, current: CurrentUser):
        return research.proposals(current.id, research_id)

    @app.get(base + "/proposals/{proposal_id}", response_model=ProposalOut)
    def proposal(research_id: str, proposal_id: str, current: CurrentUser):
        return research.proposal(current.id, research_id, proposal_id)

    @app.post(base + "/proposals", response_model=ProposalOut)
    def propose_plan(research_id: str, body: ProposePlan, current: CurrentUser):
        return research.propose_plan(current.id, research_id, body)

    @app.post(base + "/proposals/measurements", response_model=ProposalOut)
    def propose_measurements(research_id: str, body: ProposeMeasurements, current: CurrentUser):
        return research.propose_measurements(current.id, research_id, body)

    @app.post(base + "/proposals/{proposal_id}/resolve", response_model=ResearchOut)
    def resolve_proposal(
        research_id: str, proposal_id: str, body: ResolveProposal, current: CurrentUser
    ):
        return research.resolve_proposal(current.id, research_id, proposal_id, body)

    @app.get(base + "/trial", response_model=ResearchTrial | None)
    def trial(research_id: str, current: CurrentUser):
        return research.get(current.id, research_id).get("trial")

    @app.post(base + "/materials/transform", response_model=SavedTransformOut | SavedReductionOut)
    def transform_materials(research_id: str, body: TransformMaterials, current: CurrentUser):
        return research.transform_materials(current.id, research_id, body)

    @app.post(base + "/materials/scope", response_model=ScopedMaterialsOut)
    def scope_materials(research_id: str, body: ScopeMaterials, current: CurrentUser):
        return research.scope_materials(current.id, research_id, body)

    @app.post(base + "/materials/categories", response_model=ScopedMaterialsOut)
    def select_material_categories(
        research_id: str, body: SelectMaterialCategories, current: CurrentUser
    ):
        result = research.select_material_categories(current.id, research_id, body)
        return {"materials": result["materials"]}

    @app.post(base + "/reductions/{calculation_id}/materials", response_model=ReductionMaterialsOut)
    def select_material_components(
        research_id: str,
        calculation_id: str,
        body: SelectMaterialReductionComponents,
        current: CurrentUser,
    ):
        return research.select_material_reduction_components(
            current.id,
            research_id,
            calculation_id,
            body,
        )

    @app.get(base + "/transforms/{variable_id}", response_model=TransformProduct)
    def transform(research_id: str, variable_id: str, current: CurrentUser):
        return research.transform(current.id, research_id, variable_id)

    @app.get(base + "/transforms/{variable_id}/comparison", response_model=TransformComparison)
    def transform_comparison(research_id: str, variable_id: str, current: CurrentUser):
        from grammosaic.research.transforms import compare

        return compare(research, current.id, research_id, variable_id)

    @app.get(base + "/reductions/{calculation_id}", response_model=ReductionFit)
    def reduction(research_id: str, calculation_id: str, current: CurrentUser):
        return research.reduction(current.id, research_id, calculation_id)

    @app.post(base + "/trial/save-materials", response_model=ResearchOut)
    def save_trial_materials(research_id: str, body: SaveTrialMaterials, current: CurrentUser):
        return research.save_trial_materials(current.id, research_id, body)

    @app.post(base + "/trial/discard", response_model=ResearchOut)
    def discard_trial(research_id: str, body: DiscardResearchTrial, current: CurrentUser):
        return research.discard_trial(current.id, research_id, body)

    @app.post(base + "/bag", response_model=ResearchOut)
    def add(research_id: str, body: AddBagVariables, current: CurrentUser):
        return research.add_variables(
            current.id,
            research_id,
            body.variables,
            body.restore_excluded,
            material_ids=body.material_ids,
        )

    @app.delete(base + "/bag/{material_id}", response_model=ResearchOut)
    def remove(research_id: str, material_id: str, current: CurrentUser):
        return research.remove_variable(current.id, research_id, material_id)

    @app.patch(base + "/materials/{material_id}", response_model=ResearchOut)
    def rename_material(
        research_id: str, material_id: str, body: RenameMaterial, current: CurrentUser
    ):
        return research.rename_material(current.id, research_id, material_id, body)

    @app.post(base + "/exclusions", response_model=ResearchOut)
    def exclude_object(research_id: str, body: ExcludeResearchObject, current: CurrentUser):
        return research.exclude_object(current.id, research_id, body)

    @app.delete(base + "/exclusions/{kind}/{identity}", response_model=ResearchOut)
    def restore_exclusion(
        research_id: str, kind: str, identity: str, body: Operation, current: CurrentUser
    ):
        return research.restore_exclusion(current.id, research_id, kind, identity, body)

    @app.put(base + "/exploration", response_model=ResearchOut)
    def save_exploration(research_id: str, body: SaveExploration, current: CurrentUser):
        return research.save_exploration(current.id, research_id, body.query)

    @app.post(base + "/samples/read", response_model=CommonSampleView, response_model_exclude_unset=True)
    def sample_read(research_id: str, body: CommonSampleRead, current: CurrentUser):
        return read_sample(research, current.id, research_id, body)

    @app.post(base + "/samples/pairing/read")
    def pairing_read(research_id: str, body: PairingReview, current: CurrentUser):
        return read_pairing(research, current.id, research_id, body)

    @app.post(base + "/samples/pairing/compare")
    def pairing_compare(research_id: str, body: PairingScenarioEvaluate, current: CurrentUser):
        return evaluate_scenario(research, current.id, research_id, body)

    @app.post(base + "/exploration/read", response_model=ExplorationResult)
    def explore(research_id: str, body: ResearchExplorationQuery, current: CurrentUser):
        return research.read_exploration(current.id, research_id, body)

    @app.get(base + "/materials/{material_id}/interpretation", response_model=MeasurementReading)
    def measurement_reading(research_id: str, material_id: str, current: CurrentUser):
        return research.measurement_reading(current.id, research_id, material_id)

    @app.put(base + "/materials/{material_id}/interpretation", response_model=MeasurementReading)
    def interpret_measurement(
        research_id: str,
        material_id: str,
        body: SaveMeasurementInterpretation,
        current: CurrentUser,
    ):
        return research.save_measurement_interpretation(current.id, research_id, material_id, body)

    @app.post(base + "/exploration/compare", response_model=SampleComparison)
    def compare_samples(research_id: str, body: CompareExplorationSamples, current: CurrentUser):
        from grammosaic.research.sample_comparison import compare_explorations

        return compare_explorations(research, current.id, research_id, body.left, body.right)

    @app.post(base + "/exploration/map", response_model=ExplorationResult)
    def exploration_map(research_id: str, body: ResearchExplorationQuery, current: CurrentUser):
        return research.read_exploration(current.id, research_id, body, full_population=True)

    @app.get(base + "/plans", response_model=list[WorkspacePlan])
    def plans(research_id: str, current: CurrentUser):
        return research.plans(current.id, research_id)

    @app.get(base + "/plans/{plan_id}", response_model=WorkspacePlan)
    def plan(research_id: str, plan_id: str, current: CurrentUser):
        return research.plan(current.id, research_id, plan_id)

    @app.post(base + "/plans", response_model=WorkspacePlan)
    def create_plan(research_id: str, body: SaveWorkspacePlan, current: CurrentUser):
        return research.save_plan(current.id, research_id, body)

    @app.patch(base + "/plans/{plan_id}", response_model=WorkspacePlan)
    def save_plan(research_id: str, plan_id: str, body: SaveWorkspacePlan, current: CurrentUser):
        return research.save_plan(current.id, research_id, body, plan_id)

    @app.post(base + "/plans/{plan_id}/prepare", response_model=PreparationOut)
    def prepare_plan(
        research_id: str, plan_id: str, body: PrepareWorkspacePlan, current: CurrentUser
    ):
        return research.prepare_plan(current.id, research_id, plan_id, body)

    @app.post(base + "/plans/{plan_id}/compile", response_model=PlanOut)
    def compile_plan(
        research_id: str, plan_id: str, body: CompileWorkspacePlan, current: CurrentUser
    ):
        return research.compile_plan(current.id, research_id, plan_id, body)

    @app.post(base + "/plans/common-sample/start", response_model=CommonSampleStartOut)
    def start_common_sample(research_id: str, body: StartCommonSample, current: CurrentUser):
        return research.start_common_sample(current.id, research_id, body)

    @app.get(base + "/common-sample/{preparation_job_id}", response_model=CommonSampleReading)
    def common_sample_read(research_id: str, preparation_job_id: str, current: CurrentUser):
        return read_common_sample(research, current.id, research_id, preparation_job_id)

    @app.post(base + "/plans/{plan_id}/start", response_model=WorkspacePlanStartOut)
    def start_plan(research_id: str, plan_id: str, body: StartWorkspacePlan, current: CurrentUser):
        return research.start_plan(current.id, research_id, plan_id, body)
