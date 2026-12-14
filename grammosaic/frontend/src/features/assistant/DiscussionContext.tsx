import {
  ReferenceReading,
  explorationReferenceForSnapshot,
  type OpenExploration,
} from "./ReferenceReading";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { CommonSampleDialog } from "../samples/CommonSampleDialog";
import { Modal } from "../../shared/Modal";
import { createPortal } from "react-dom";
import type { ResearchContinuity } from "../../shared/api/continuity";
import type { components } from "../../shared/api/generated";
import { additiveContrastLabel } from "../results/RelationshipResult";

import type { Study } from "../../shared/study";
import type { Task, TaskDetail } from "./taskState";
import { request } from "../../shared/api/client";
import { ContinuityControls } from "../analysis/ContinuityControls";
import {
  applyReadingPosition,
  type ReadingPosition,
} from "../sources/evidenceNavigation";
import { discussionPosition, originalChartPosition } from "./discussionPosition";

import { workspaceApi, type ResearchObjectReference } from "../../shared/api/workspace";

type Snapshot = components["schemas"]["TaskOut"]["references"][number];
function SampleHistory({ study, snapshot }: {
  study: string;
  snapshot: Extract<Snapshot, {kind: "common_sample"}>;
}) {
  const [open, setOpen] = useState(false);
  const sample = snapshot.value;
  const columns = Object.entries(sample.columns);
  return <>
    <button className="text-button" onClick={() => setOpen(true)}>查看讨论时的共同样本 · {sample.count}</button>
    {open && <CommonSampleDialog research={study} sampleRef={sample.sample_ref} focus={snapshot.request.sample_reading}
      axes={columns.length === 2 && columns.every(([, col]) => col.kind !== "continuous") ? columns.map(([key]) => key) : undefined}
      paired={sample.unit === "language_society_pair"} close={() => setOpen(false)} />}
  </>;
}

function SingleDiscussionContext({
  task,
  study,
  snapshot,
  onResume,
  variableNames,
  openCard,
  initiallyOpen = false,
}: {
  task?: TaskDetail;
  study?: Study;
  snapshot: Snapshot;
  initiallyOpen?: boolean;
  variableNames?: Record<string, string>;
  openCard?: (id: string) => void;
  onResume?: (position: ReadingPosition) => void;
}) {
  const target =
    task && (!study || task.research_id === study.server.id)
      ? discussionPosition(task, snapshot)
      : undefined;
  const [navigation, setNavigation] = useState<ResearchContinuity | null>(null);
  const navigationKey = `${task?.id}:${task?.generation}:${study?.server.id}`;
  useEffect(() => setNavigation(null), [navigationKey]);
  const value = snapshot.request;
  if (
    !value ||
    (value.kind !== "wide" &&
      value.kind !== "inclusion" &&
      value.kind !== "result" &&
      value.kind !== "predictive" &&
      value.kind !== "input" &&
      value.kind !== "code" &&
      value.kind !== "visualization")
  )
    return null;
  const index = value.kind === "result" ? value.contrast_index : null;
  const result = snapshot.kind === "result" && "plan" in snapshot.value ? snapshot.value.value : undefined;
  const visual = snapshot.kind === "code" ? snapshot.visual_selection : undefined;
  const label =
    value.kind === "result" && value.category_difference_selection
      ? `所选 ${value.category_difference_selection.cells.length} 格概率差`
      : value.kind === "result" && value.family_comparison
      ? "所选语系关联"
      : result && index != null && result.contrasts[index]
        ? additiveContrastLabel(result.input, result.contrasts[index])
        : result && index != null
          ? "原结果未提供此对比"
          : index != null
            ? `原对比 ${index + 1}`
            : "全部原对比";
  return (
    <AssistantDetail
      initiallyOpen={initiallyOpen}
      discussionReference={
        explorationReferenceForSnapshot(snapshot) ?? snapshot.request
      }
      className="discussion-context"
      aria-label="提交时的图形讨论背景"
      title={
        <>
          {" "}
          讨论时所看资料 ·{" "}
          {value.kind === "visualization"
            ? value.selection_label || "原领域视图"
            : value.kind === "code"
              ? `${visual?.title ?? value.artifact_name ?? "原代码产物"}${visual?.items.length === 1 ? ` · ${visual.items[0].label}` : value.selection_ids?.length ? ` · 所选 ${value.selection_ids.length} 个对象` : ""}${value.row_indices?.length ? ` · 所选 ${value.row_indices.length} 条记录` : ""}`
              : value.kind === "input"
                ? "原分析输入"
                : value.kind === "wide"
                  ? "原资料视图"
                  : value.kind === "inclusion"
                    ? "原纳入分析"
                    : value.kind === "predictive"
                      ? `${value.prediction_kind === "prior" ? "先验" : "后验"}预测${value.group ? " · 所选分组" : ""}`
                      : label}{" "}
        </>
      }
    >
      {(close) => (
        <>
          {study && task && target && (
            <>
              <button
                type="button"
                disabled={!!navigation}
                onClick={() =>
                  setNavigation({
                    ...study.context.continuity,
                    version: "research-continuity-v1",
                    reading: target,
                    return_to: study.context.continuity?.reading ?? null,
                  })
                }
              >
                {navigation
                  ? "返回中…"
                  : value.kind === "wide" ||
                      value.kind === "inclusion" ||
                      value.kind === "input"
                    ? "回到讨论时的资料"
                    : value.kind === "visualization"
                      ? "回到讨论时的领域视图"
                      : value.kind === "code"
                        ? "回到讨论时的图表与数表"
                        : value.kind === "predictive"
                          ? "回到讨论时的预测"
                          : "回到讨论时的原对比"}
              </button>
              <ContinuityControls
                key={navigationKey}
                study={study}
                quiet
                autoSave={!!navigation}
                value={navigation}
                onSaved={() => {
                  const reading = navigation?.reading;
                  setNavigation(null);
                  if (reading) {
                    close();
                    if (onResume) onResume(reading);
                    else applyReadingPosition(study, reading);
                  }
                }}
              />
            </>
          )}
          {study && task && snapshot?.kind === "predictive" && !target && (
            <p>这份讨论无法直接返回原模型；下方仍可阅读当时保存的预测检查。</p>
          )}
          <ReferenceReading
            snapshot={snapshot}
            measurementVersion={study?.server.updated_at}
            onResearchChanged={study ? () => study.refresh() : undefined}
            research={study?.server.id ?? task?.research_id ?? ""}
            variableNames={variableNames}
            openCard={openCard}
          />
          {snapshot?.kind === "wide" && (
            <p>
              当时加载 {snapshot.members.value.rows.length} / 匹配{" "}
              {snapshot.members.value.total} 条记录。
            </p>
          )}
          {snapshot?.kind === "predictive" &&
            snapshot.value.status === "not_performed" && (
              <p>当时这项检查尚未执行。</p>
            )}
        </>
      )}
    </AssistantDetail>
  );
}

export function hasDiscussionReference(request: ResearchObjectReference) {
  return request.kind !== "activity" || !!request.activity_id || !!request.source;
}

export function hasObjectDetail(request: ResearchObjectReference) {
  if (!hasDiscussionReference(request)) return false;
  if (request.kind === "exploration") return !!request.object_keys?.length || !!request.coverage || !!Object.keys(request.missing_pattern ?? {}).length;
  return true;
}

function firstDiscussionTarget(refs: { request: ResearchObjectReference }[], index: number) {
  const request = refs[index].request;
  return request.kind !== "variable" && hasObjectDetail(request) && !refs.slice(0, index).some(
    prior => JSON.stringify(prior.request) === JSON.stringify(request)
  );
}

function originalFigureLabel(ref: ResearchObjectReference) {
  if (ref.kind === "result") return ref.category_difference_selection
    ? `回到原图 · ${ref.category_difference_selection.cells.length} 格概率差`
    : ref.family_comparison || ref.contrast_index != null ? "回到原图 · 所选对比" : "回到原模型结果";
  if (ref.kind === "visualization") return ref.selection_label ? "回到原图 · " + ref.selection_label : "回到原分布图";
  if (ref.kind === "code" && ref.selection_ids?.length) return `回到原图 · ${ref.selection_ids.length} 个选中对象`;
  if (ref.kind === "code" && ref.artifact_name?.endsWith(".view.json")) return "回到原图 · " + ref.artifact_name;
}

function OriginalFigureLink({ research, reference, snapshot, onResume }: {
  research: string; reference: ResearchObjectReference; snapshot?: Snapshot;
  onResume: (position: ReadingPosition) => void;
}) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const pending = useRef<AbortController | null>(null);
  const identity = JSON.stringify([research, reference]);
  useEffect(() => () => pending.current?.abort(), [identity]);
  return <div className="discussion-original">
    <button type="button" disabled={busy} onClick={async () => {
      const controller = new AbortController();
      pending.current = controller;
      setBusy(true);
      setError("");
      try {
        const original = snapshot ?? await workspaceApi.readReference(research, reference, controller.signal);
        const position = originalChartPosition(original);
        if (!position) throw new Error("无法定位这次讨论所用的原图。");
        if (!controller.signal.aborted) onResume(position);
      } catch (failure) {
        if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : "读取原图失败");
      } finally { if (!controller.signal.aborted) setBusy(false); }
    }}>{originalFigureLabel(reference)} <span aria-hidden="true">↗</span></button>
    {error && <span role="alert">{error}</span>}
  </div>;
}

function FullDiscussionContext({
  task,
  study,
  onResume,
  variableNames = {},
  openCard,
  openSource,
  onExplore,
  openReferenceIndex,
}: {
  task?: TaskDetail;
  study?: Study;
  onResume?: (position: ReadingPosition) => void;
  variableNames?: Record<string, string>;
  openCard?: (id: string) => void;
  openSource?: (source: { document_id: string; release: string }) => void;
  onExplore?: OpenExploration;
  openReferenceIndex?: number;
}) {
  return (
    <>
      {task?.references.map((snapshot, index) =>
        !firstDiscussionTarget(task.references, index) ? null :
        snapshot.kind === "common_sample" ? <SampleHistory key={index} study={task.research_id} snapshot={snapshot} /> :
        onResume && task.result?.text && originalFigureLabel(snapshot.request) ? (
          <OriginalFigureLink key={index} research={task.research_id} reference={snapshot.request}
            snapshot={snapshot} onResume={onResume} />
        ) : snapshot.kind ===
            "research_path" ||
          snapshot.kind === "activity" ||
          snapshot.kind === "report" ||
          snapshot.kind === "comparison" ||
          snapshot.kind === "reduction" ||
          snapshot.kind === "transform" ||
          snapshot.kind === "material" ||
          snapshot.kind === "literature" ||
          snapshot.kind === "plan" ||
          snapshot.kind === "trial" ||
          snapshot.kind === "exploration" ? (
          <AssistantDetail
            key={index}
            initiallyOpen={openReferenceIndex === index}
            discussionReference={
              explorationReferenceForSnapshot(snapshot) ?? snapshot.request
            }
            className="discussion-context"
            title={
              <>
                {" "}
                {snapshot.kind === "activity"
                  ? (snapshot.value.activity?.title ?? snapshot.value.source_title ?? "研究记录")
                  : snapshot.kind === "research_path"
                  ? (snapshot.value.node?.title ??
                    snapshot.value.edge?.label ??
                    "研究图")
                  : snapshot.kind === "report"
                    ? snapshot.value.title
                    : snapshot.kind === "comparison"
                      ? "两个模型比较"
                      : snapshot.kind === "transform"
                        ? `加工前后${snapshot.request.object_keys?.length ? ` · 所选 ${snapshot.request.object_keys.length} 个对象` : ""}`
                        : snapshot.kind === "reduction"
                          ? "降维计算"
                          : snapshot.kind === "material"
                            ? snapshot.value.name
                            : snapshot.kind === "plan" ||
                                snapshot.kind === "literature"
                              ? snapshot.value.title
                              : snapshot.kind === "trial"
                                ? "试验材料与加工草稿"
                                : snapshot.request.selection_label ||
                                  (snapshot.request.object_keys?.length
                                    ? `所选探索对象 · ${snapshot.request.object_keys.length} 个`
                                    : "探索变量与范围")}{" "}
              </>
            }
          >
            {(close) => (
              <ReferenceReading
                snapshot={snapshot}
                measurementVersion={study?.server.updated_at}
                onResearchChanged={study ? () => study.refresh() : undefined}
                research={study?.server.id ?? task?.research_id ?? ""}
                variableNames={variableNames}
                openCard={openCard}
                openSource={openSource}
                onExplore={
                  onExplore &&
                  ((reference) => {
                    close();
                    onExplore(reference);
                  })
                }
              />
            )}
          </AssistantDetail>
        ) : (
          <SingleDiscussionContext
            key={index}
            snapshot={snapshot}
            initiallyOpen={openReferenceIndex === index}
            task={task}
            study={study}
            onResume={onResume}
            variableNames={variableNames}
            openCard={openCard}
          />
        ),
      )}
    </>
  );
}

type DiscussionProps = Omit<
  Parameters<typeof FullDiscussionContext>[0],
  "task" | "openReferenceIndex"
> & { task?: Task };

export function DiscussionContext(props: DiscussionProps) {
  if (!props.task) return null;
  if ("input" in props.task)
    return <FullDiscussionContext {...props} task={props.task} />;
  return (
    <LazyDiscussionContext
      key={`${props.task.id}:${props.task.generation}`}
      {...props}
      task={props.task}
    />
  );
}

function discussionLabel(kind: string) {
  const labels: Record<string, string> = {
    activity: "研究记录",
    research_path: "研究图",
    report: "研究报告",
    comparison: "模型比较",
    reduction: "降维结果",
    transform: "加工前后",
    material: "研究材料",
    literature: "文献",
    plan: "分析方法",
    trial: "试验材料",
    exploration: "变量探索",
    common_sample: "共同样本",
    wide: "讨论时的资料",
    inclusion: "样本纳入",
    result: "讨论时的结果",
    predictive: "预测检查",
    input: "分析输入",
    code: "代码产物",
    visualization: "领域图形",
  };
  return labels[kind] ?? "讨论资料";
}

function LazyDiscussionContext({
  task,
  ...props
}: DiscussionProps & { task: components["schemas"]["TaskSummary"] }) {
  const [detail, setDetail] = useState<TaskDetail>();
  const [selected, setSelected] = useState<number>();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const pending = useRef<AbortController | null>(null);
  useEffect(() => () => pending.current?.abort(), []);
  if (detail)
    return (
      <FullDiscussionContext
        {...props}
        task={detail}
        openReferenceIndex={selected}
      />
    );
  return (
    <>
      {task.references.map((reference, index) =>
        !firstDiscussionTarget(task.references, index) ? null :
        props.onResume && task.result?.text && originalFigureLabel(reference.request) ? (
          <OriginalFigureLink key={index} research={task.research_id} reference={reference.request} onResume={props.onResume} />
        ) : (
          <div className="assistant-detail discussion-context" key={index}>
            <button
              type="button"
              className="assistant-detail-trigger"
              disabled={loading}
              onClick={async () => {
                const controller = new AbortController();
                pending.current = controller;
                setLoading(true);
                setError("");
                try {
                  const saved = await request<TaskDetail>(
                    `/researches/${task.research_id}/tasks/${task.id}`,
                    { signal: controller.signal },
                  );
                  if (
                    saved.id !== task.id ||
                    saved.research_id !== task.research_id ||
                    saved.generation !== task.generation
                  )
                    throw new Error("讨论已更新，请重新打开。");
                  setSelected(index);
                  setDetail(saved);
                } catch (failure) {
                  if (!controller.signal.aborted)
                    setError(
                      failure instanceof Error ? failure.message : "读取失败",
                    );
                } finally {
                  setLoading(false);
                }
              }}
            >
              {reference.label || discussionLabel(reference.request.kind)}
              {reference.request.kind === "code" && !!reference.request.selection_ids?.length &&
                ` · 所选 ${reference.request.selection_ids.length} 个对象`}
              {reference.request.kind === "result" && reference.request.category_difference_selection &&
                ` · 所选 ${reference.request.category_difference_selection.cells.length} 格`}
            </button>
          </div>
        ),
      )}
      {error && <p role="alert">{error}</p>}
    </>
  );
}

/** Portals keep each reading window outside the assistant host that it docks. */
export function AssistantDetail({
  title,
  children,
  className,
  triggerIcon,
  discussionReference,
  initiallyOpen = false,
}: {
  initiallyOpen?: boolean;
  title: ReactNode;
  children: ReactNode | ((close: () => void) => ReactNode);
  className?: string;
  triggerIcon?: ReactNode;
  discussionReference?: ResearchObjectReference | null | "inherit";
}) {
  const [open, setOpen] = useState(initiallyOpen);
  const [heading, setHeading] = useState(
    typeof title === "string" ? title : "讨论资料",
  );
  return (
    <div
      className={
        className ? `assistant-detail ${className}` : "assistant-detail"
      }
    >
      <button
        type="button"
        className="assistant-detail-trigger"
        title={typeof title === "string" ? title : undefined}
        aria-label={
          triggerIcon && typeof title === "string" ? title : undefined
        }
        onClick={(event) => {
          setHeading(
            typeof title === "string"
              ? title
              : event.currentTarget.textContent?.trim() || "讨论资料",
          );
          setOpen(true);
        }}
      >
        {triggerIcon ?? title}
      </button>
      {open &&
        createPortal(
          <Modal
            title={heading}
            layout="reading"
            discussionReference={discussionReference}
            close={() => setOpen(false)}
          >
            {typeof children === "function"
              ? children(() => setOpen(false))
              : children}
          </Modal>,
          document.body,
        )}
    </div>
  );
}
