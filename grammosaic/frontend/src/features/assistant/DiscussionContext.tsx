import { ReferencedDefinition, variableLabel } from "../measurements/ReferencedDefinition";
import { isMessageCitation, researchReferenceKey } from "../../shared/ResearchElement";
import { viewLabel } from "../samples/readingLabels";
import { quoteCaption } from "../../shared/MessageDiscussion";
import { locatedSampleTitle } from "../samples/sampleReadings";
import { memberFocusLabel } from "../code/chartMemberTables";
import { isTable } from "../code/runOutputs";
import type { CodeRunSummary } from "../../shared/api/code";
import {
  ReferenceReading,
  PendingReferenceReading,
  explorationReferenceForSnapshot,
  type OpenExploration,
} from "./ReferenceReading";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { TraceButton } from "../evidence/EvidenceReader";
import { CommonSampleDialog } from "../samples/CommonSampleDialog";
import { Modal } from "../../shared/Modal";
import { createPortal } from "react-dom";
import type { ResearchContinuity } from "../../shared/api/continuity";
import { fileTitle, projectTitle, selectedFile, type UploadReference } from "../files/discussionFiles";
import type { components } from "../../shared/api/generated";

import type { Study } from "../../shared/study";
import type { Task, TaskDetail } from "./taskState";
import { request } from "../../shared/api/client";
import { ContinuityControls } from "../analysis/ContinuityControls";
import {
  applyReadingPosition,
  type ReadingPosition,
} from "../sources/evidenceNavigation";
import { discussionPosition, readingForReference } from "./discussionPosition";
import type { ResearchObjectReference } from "../../shared/api/workspace";

type Snapshot = components["schemas"]["TaskOut"]["references"][number];
export function SampleHistory({
  study,
  reference,
  title,
}: {
  study: string;
  reference: Extract<ResearchObjectReference, { kind: "common_sample" }>;
  title?: string;
}) {
  const [open, setOpen] = useState(false);
  const source = reference.source_record;
  const original = source && <TraceButton research={study}
    label={title ?? "查看原观察 " + (source.observation_id ?? source.object_key)}
    target={{ kind: "observation", id: reference.sample_ref, source_record: source }}
  />;
  if (original && title) return original;
  return (
    <>
      {original}
      <span className={title ? "assistant-detail" : undefined}>
        <button type="button" className={title ? "assistant-detail-trigger" : "text-button"}
          title={title} onClick={() => setOpen(true)}>
          {title ?? "查看讨论时的" + locatedSampleTitle(reference.sample_ref, reference.sample_reading)}
        </button>
      </span>
      {open && createPortal(
        <CommonSampleDialog
          research={study}
          sampleRef={reference.sample_ref}
          focus={reference.sample_reading}
          close={() => setOpen(false)}
        />,
        document.body,
      )}
    </>
  );
}

function SingleDiscussionContext({
  task,
  study,
  snapshot,
  onResume,
  variableNames,
  initiallyOpen = false,
}: {
  task?: TaskDetail;
  study?: Study;
  snapshot: Snapshot;
  initiallyOpen?: boolean;
  variableNames?: Record<string, string>;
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
  if (value.kind !== "code" && value.kind !== "visualization") return null;
  const visual =
    snapshot.kind === "code" ? snapshot.visual_selection : undefined;
  const result = snapshot.kind === "code" && !("scope" in snapshot.value)
    ? snapshot.value.artifacts?.find((file) => file.name === snapshot.request.artifact_name)?.science
    : undefined;
  return (
    <AssistantDetail
      initiallyOpen={initiallyOpen}
      discussionReference={
        explorationReferenceForSnapshot(snapshot) ?? snapshot.request
      }
      className="discussion-context"
      aria-label="提交时的图形讨论背景"
      title={result ? "查看讨论时的逐项结果　" + result.title :
        <>
          讨论时所看资料　{" "}
          {value.kind === "visualization"
            ? viewLabel(value, {title: snapshot.kind === "visualization" ? snapshot.value.title : undefined})
            : `${visual?.title ?? value.artifact_name ?? "原计算结果"}${visual?.items.length === 1 ? ` · ${visual.items[0].label}` : value.selection_ids?.length ? ` · 所选 ${value.selection_ids.length} 个对象` : ""}${value.row_indices?.length ? ` · 所选 ${value.row_indices.length} 条记录` : ""}`}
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
                  : value.kind === "visualization"
                    ? "回到讨论时的视图"
                    : "回到讨论时的图表与数表"}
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
          <ReferenceReading
            snapshot={snapshot}
            measurementVersion={study?.server.updated_at}
            onResearchChanged={study ? () => study.refresh() : undefined}
            research={study?.server.id ?? task?.research_id ?? ""}
            variableNames={variableNames}
          />
        </>
      )}
    </AssistantDetail>
  );
}

export function hasDiscussionReference(request: ResearchObjectReference) {
  return (
    request.kind !== "activity" || !!request.activity_id || !!request.source
  );
}

type SummaryReference = components["schemas"]["TaskSummary"]["references"][number];
type RunDirectory = ReadonlyMap<string, CodeRunSummary>;

function discussionTargets<T extends Snapshot | SummaryReference>(refs: T[], runs?: RunDirectory) {
  const seen = new Set<string>();
  // Keep the original index so a summary opens the same captured reference.
  const counts = new Map<string, number>();
  const targets = refs.flatMap((item, index) => {
    const ref = item.request;
    if (!hasDiscussionReference(ref)) return [];
    const key = researchReferenceKey(ref);
    if (seen.has(key)) return [];
    seen.add(key);
    const caption = "label" in item ? item.label : capturedCaption(item);
    const label = originalReadingLabel(ref, runs, caption);
    if (label) counts.set(label, (counts.get(label) ?? 0) + 1);
    return [{ item, index, label }];
  });
  // A search or a revision can reuse a title. Number references, not editions.
  return targets.map((target, i) => {
    const { label } = target;
    return label && (counts.get(label) ?? 0) > 1
      ? { ...target, label: `引用 ${i + 1}，${label}` }
      : target;
  });
}

function capturedCaption(snapshot: Snapshot) {
  if (snapshot.kind === "visualization") return snapshot.value.title;
  if (snapshot.kind !== "code") return;
  const visual = snapshot.visual_selection;
  const title = visual?.title || ("title" in snapshot.value ? snapshot.value.title : undefined);
  const item = visual?.items.length === 1 ? visual.items[0].label : undefined;
  return item && item !== title ? [title, item].filter(Boolean).join("，") : title;
}

function selectedLabel(ref: Extract<ResearchObjectReference, {kind:"code"}>) {
  const f = ref.member_focus;
  if (!f) return "所选 " + ref.selection_ids?.length + " 个对象";
  return memberFocusLabel(f, (ref.selection_ids?.length ?? 0) > 1);
}

function originalReadingLabel(ref: ResearchObjectReference, runs?: RunDirectory, title?: string) {
  if (ref.kind === "visualization")
    return "回到原图，" + viewLabel(ref, { title });
  if (ref.kind !== "code" || !ref.artifact_name) return;
  const file = runs?.get(ref.run_id)?.artifacts?.find(item => item.name === ref.artifact_name);
  // When the original is unavailable the discussion still has its captured rows.
  if (runs && !file) return;
  const caption = title && title !== ref.artifact_name ? title : undefined;
  if (ref.selection_ids?.length) {
    const detail = ref.member_focus || ref.selection_ids.length > 1 || !caption
      ? selectedLabel(ref) : undefined;
    return "提问时的选区，" + [caption, detail].filter(Boolean).join("，");
  }
  if (ref.artifact_name?.endsWith(".view.json"))
    return caption ? "提问时的图，" + caption : "查看提问时的图";
  if (file && isTable(file)) {
    const rows = ref.row_indices;
    const detail = rows?.length === 1 ? `第 ${rows[0] + 1} 条记录`
      : rows?.length ? `所选 ${rows.length} 条记录` : undefined;
    return ["提问时的原表", file.name, detail].filter(Boolean).join("，");
  }
}

function OriginalReadingLink({
  reference,
  label,
  onResume,
}: {
  reference: ResearchObjectReference;
  label: string;
  onResume: (position: ReadingPosition) => void;
}) {
  // The summary already contains the saved location. Only the destination
  // reader needs to load the original file and its members.
  const position = readingForReference(reference);
  if (!position) return null;
  return (
    <div className="discussion-original">
      <button type="button" onClick={() => onResume(position)}>
        {label}
        <span aria-hidden="true">↗</span>
      </button>
    </div>
  );
}

function ReferencedVariable({research, measurement}: {
  research: string;
  measurement: components["schemas"]["Measurement"];
}) {
  return (
    <div className="assistant-detail discussion-context">
      <ReferencedDefinition research={research} basis={{measurement}} className="assistant-detail-trigger"
        label={"查看变量定义　" + variableLabel(measurement.id)} />
    </div>
  );
}

function FullDiscussionContext({
  task,
  study,
  runsById,
  onResume,
  variableNames = {},
  openSource,
  onExplore,
  openReferenceIndex,
}: {
  task?: TaskDetail;
  study?: Study;
  runsById?: RunDirectory;
  onResume?: (position: ReadingPosition) => void;
  variableNames?: Record<string, string>;
  openSource?: (source: { document_id: string; release: string }) => void;
  onExplore?: OpenExploration;
  openReferenceIndex?: number;
}) {
  return (
    <>
      {task && discussionTargets(task.references, runsById).map(({ item: snapshot, index, label }) =>
        snapshot.kind === "variable" ? (
          <ReferencedVariable key={index} research={task.research_id} measurement={snapshot.request.measurement} />
        ) : snapshot.kind === "common_sample" ? (
          <SampleHistory
            key={index}
            study={task.research_id}
            reference={snapshot.request}
          />
        ) : onResume &&
          task.result?.text &&
          label ? (
          <OriginalReadingLink
            key={index}
            reference={snapshot.request}
            label={label}
            onResume={onResume}
          />
        ) : snapshot.kind === "research_path" ||
          snapshot.kind === "upload" ||
          snapshot.kind === "project" ||
          snapshot.kind === "activity" ||
          snapshot.kind === "report" ||
          snapshot.kind === "reduction" ||
          snapshot.kind === "transform" ||
          snapshot.kind === "material" ||
          snapshot.kind === "literature" ||
          snapshot.kind === "processing_draft" ||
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
                {snapshot.kind === "upload" ? (uploadLabel(snapshot.request, study) || snapshot.value.filename) :
                snapshot.kind === "project" ? projectTitle(snapshot.value) :
                snapshot.kind === "activity"
                  ? (quoteLabel(snapshot.request, snapshot.value.source_title) ?? snapshot.value.activity?.title ??
                    snapshot.value.source_title ??
                    "研究记录")
                  : snapshot.kind === "research_path"
                    ? (snapshot.value.node?.title ??
                      snapshot.value.edge?.label ??
                      "研究图")
                    : snapshot.kind === "report"
                      ? snapshot.value.title
                      : snapshot.kind === "transform"
                        ? `加工前后${snapshot.request.object_keys?.length ? ` · 所选 ${snapshot.request.object_keys.length} 个对象` : ""}`
                        : snapshot.kind === "reduction"
                          ? "降维计算"
                          : snapshot.kind === "material"
                            ? snapshot.value.name
                            : snapshot.kind === "literature"
                              ? snapshot.value.title
                              : snapshot.kind === "processing_draft"
                                ? "加工草稿与输入材料"
                                : viewLabel(snapshot.request)}{" "}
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

function uploadLabel(ref: UploadReference, study?: Study) {
  const files = study?.server.files ?? [];
  const file = selectedFile(ref, files);
  return file && fileTitle(file, files, ref);
}

export function DiscussionContext(props: DiscussionProps) {
  if (!props.task || (props.study && props.task.research_id !== props.study.server.id)) return null;
  const { task } = props;
  const reading = task.viewing;
  const originalReading = () => {
    if (!reading || !hasDiscussionReference(reading) || !task.references.every(ref => isMessageCitation(ref.request))) return null;
    if (reading.kind === "variable")
      return <ReferencedVariable research={task.research_id} measurement={reading.measurement} />;
    if (reading.kind === "common_sample")
      return <SampleHistory study={task.research_id} reference={reading} />;
    const label = originalReadingLabel(reading, props.runsById);
    if (props.onResume && label)
      return <OriginalReadingLink label={label} reference={reading} onResume={props.onResume} />;
    return (
      <AssistantDetail title={`提问时的${reading.kind === "exploration" || reading.kind === "visualization"
        ? viewLabel(reading) : discussionLabel(reading.kind)}`}
        className="discussion-context" discussionReference={reading}>
        {(close) => (
          <PendingReferenceReading retained research={task.research_id} reference={reading}
            variableNames={props.variableNames}
            openSource={props.openSource} onExplore={props.onExplore && (reference => {
              close();
              props.onExplore?.(reference);
            })} />
        )}
      </AssistantDetail>
    );
  };
  return <>
    {originalReading()}
    {"input" in props.task ? <FullDiscussionContext {...props} task={props.task} /> :
    <LazyDiscussionContext
      key={`${props.task.id}:${props.task.generation}`}
      {...props}
      task={props.task}
    />}
  </>;
}

function quoteLabel(request: ResearchObjectReference, title?: string | null) {
  if (request.kind !== "activity" || !isMessageCitation(request)) return;
  const speaker = title === "用户消息" ? "研究者" : title === "助手回复" ? "助手" : "";
  return quoteCaption(speaker, request.excerpt);
}

function discussionLabel(kind: string) {
  const labels: Record<string, string> = {
    activity: "研究记录",
    research_path: "研究图",
    report: "研究报告",
    project: "上传项目",
    reduction: "降维结果",
    transform: "加工前后",
    material: "研究材料",
    literature: "文献",
    processing_draft: "加工草稿",
    exploration: "变量探索",
    common_sample: "共同样本",
    code: "计算结果",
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
      {discussionTargets(task.references, props.runsById).map(({ item: reference, index, label }) =>
        reference.request.kind === "variable" ? (
          <ReferencedVariable key={index} research={task.research_id} measurement={reference.request.measurement} />
        ) : reference.request.kind === "common_sample" ? (
          <SampleHistory
            key={index}
            study={task.research_id}
            reference={reference.request}
          />
        ) : props.onResume &&
          task.result?.text &&
          label ? (
          <OriginalReadingLink
            key={index}
            reference={reference.request}
            label={label}
            onResume={props.onResume}
          />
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
              {reference.request.kind === "code" && reference.request.artifact_name?.endsWith(".science.json") &&
                "查看讨论时的逐项结果　"}
              {reference.request.kind === "exploration" || reference.request.kind === "visualization"
                ? viewLabel(reference.request, { title: reference.label })
                : (reference.request.kind === "upload" && uploadLabel(reference.request, props.study))
                || quoteLabel(reference.request, reference.label) || reference.label || discussionLabel(reference.request.kind)}
              {reference.request.kind === "code" &&
                !!reference.request.selection_ids?.length &&
                "，" + selectedLabel(reference.request)}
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
  discussionReference,
  initiallyOpen = false,
}: {
  initiallyOpen?: boolean;
  title: ReactNode;
  children: ReactNode | ((close: () => void) => ReactNode);
  className?: string;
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
        onClick={(event) => {
          setHeading(
            typeof title === "string"
              ? title
              : event.currentTarget.textContent?.trim() || "讨论资料",
          );
          setOpen(true);
        }}
      >
        {title}
      </button>
      {open &&
        createPortal(
          <Modal
            title={discussionReference && discussionReference !== "inherit"
              && discussionReference.kind === "exploration" && discussionReference.selection_label
              ? "核对探索选区" : heading}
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
