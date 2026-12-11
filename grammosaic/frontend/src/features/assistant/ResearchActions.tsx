import { ReferenceReading, PendingReferenceReading } from "./ReferenceReading";
import { createPortal } from "react-dom";
import { AssistantDetail } from "./DiscussionContext";
import { useEffect, useRef, useState } from "react";
import {
  researchActionsApi,
  type ResearchActionReceipt,
  type ResearchQuestion,
} from "../../shared/api/researchActions";
import {
  type RelationshipJob,
  type RelationshipPlan,
} from "../../shared/api/relationships";
import { useRead } from "../../shared/useRead";
import { ReadFeedback } from "../../shared/ReadFeedback";
import type { Study } from "../../shared/study";
import { activeTask, type Task } from "./taskState";
import type { ResearchActions as Actions } from "./useResearchActions";
import "./research-actions.css";
import { predictorIds } from "../analysis/relationshipModel";
import { FileUpload } from "../files/FileUpload";
import type { ResearchFile } from "../../shared/api/files";

const jobLabels = {
  queued: "排队中",
  running: "执行中",
  ready: "输入已准备",
  succeeded: "执行成功",
  failed: "失败",
  stopped: "已停止",
  interrupted: "已中断",
};

function QuestionCard({
  question,
  actions,
  study,
  enabled,
  answering,
  onWriteReply,
}: {
  question: ResearchQuestion;
  actions: Actions;
  study: Study;
  enabled: boolean;
  answering: boolean;
  onWriteReply?: (id: string) => void;
}) {
  const [uploaded, setUploaded] = useState<ResearchFile>();
  const answered = actions.state?.choices.find(
    (choice) => choice.question_id === question.id,
  );
  const proposal =
    question.options.length === 1 ? question.options[0] : undefined;
  const canDeclineProposal =
    question.allow_refusal &&
    proposal?.action === "adopt_proposal" &&
    Boolean(proposal.target?.proposal_id);
  if (answered)
    return (
      <section className="research-question" aria-label="已回复的问题">
        <h3>{question.question}</h3>

        <div className="research-choice-receipt" role="status">
          <strong>
            {
              {
                select: "已选择",
                free_text: "已提交回答",
                refuse: canDeclineProposal ? "已记录不采用此方案" : "已记录回复",
                defer: "已暂缓",
              }[answered.outcome]
            }
          </strong>
          {answered.selected && <p>{answered.selected.label}</p>}
          {answered.text && <p className="preserve-text">{answered.text}</p>}
        </div>
      </section>
    );
  const locked = actions.busy || actions.unknown || !enabled;
  const submit = async (
    answer:
      | { outcome: "select"; option_id: string }
      | { outcome: "free_text"; text: string }
      | { outcome: "refuse" },
  ) => {
    if (locked) return;
    try {
      await actions.reply({
        question_id: question.id,
        text: "",
        ...answer,
      });
    } catch {
      /* The shared hook preserves the original operation for retry. */
    }
  };
  const options = question.options.length > 0 && (
    <div className="research-options">
      {question.options.map((option) => {
        const action = {
          execute: "开始分析",
          adopt_proposal: "采用方案",
          read: "提交选择",
          defer: "提交选择",
        }[option.action];
        return (
          <article className="research-option" key={option.id}>
            {question.options.length > 1 && option.recommended_reason && (
              <small>推荐</small>
            )}
            <button
              type="button"
              className={`research-option-select${question.options.length === 1 ? " primary" : ""}`}
              disabled={locked}
              onClick={() => void submit({ outcome: "select", option_id: option.id })}
            >
              {action}：{option.label}
            </button>
            {option.reason.trim() !== option.label.trim() && (
              <p className="research-option-reason">{option.reason}</p>
            )}
            {option.consequence && option.consequence !== option.reason && (
              <p className="research-consequence">
                对后续工作的影响：{option.consequence}
              </p>
            )}
            {option.gaps?.length ||
            (option.recommended_reason &&
              option.recommended_reason !== option.reason) ||
            option.target?.workspace_plan_id ? (
              <div className="research-option-details">
                {option.recommended_reason &&
                  option.recommended_reason !== option.reason && (
                    <p>{option.recommended_reason}</p>
                  )}
                {!!option.gaps?.length && (
                  <ul>
                    {option.gaps.map((gap, i) => (
                      <li key={i}>{gap}</li>
                    ))}
                  </ul>
                )}
                {option.target?.workspace_plan_id && (
                  <AssistantDetail
                    title="阅读当前保存方案"
                    discussionReference={{
                      kind: "plan",
                      plan_id: option.target.workspace_plan_id,
                    }}
                  >
                    <PendingReferenceReading
                      research={study.server.id}
                      reference={{
                        kind: "plan",
                        plan_id: option.target.workspace_plan_id,
                      }}
                    />
                  </AssistantDetail>
                )}
              </div>
            ) : null}
          </article>
        );
      })}
    </div>
  );
  return (
    <section
      className="research-question"
      aria-label="助手的正式问题"
      data-question-id={question.id}
    >
      <h3 tabIndex={-1}>{question.question}</h3>
      {question.rationale && <p className="question-reason">{question.rationale}</p>}
      {(question.gaps.length > 0 || !!question.affected_work?.length) && (
        <dl className="question-context">
          {question.gaps.length > 0 && (
            <div>
              <dt>待确认</dt>
              <dd>{question.gaps.map((gap, i) => <span key={i}>{gap}</span>)}</dd>
            </div>
          )}
          {!!question.affected_work?.length && (
            <div aria-label="回答影响的工作">
              <dt>影响</dt>
              <dd>{question.affected_work.map((work, i) => <span key={i}>{work}</span>)}</dd>
            </div>
          )}
        </dl>
      )}
      {question.visual && <p>{question.visual.description}</p>}
      {options}
      <div className="research-question-actions">
        {canDeclineProposal && (
          <button
            type="button"
            disabled={locked}
            onClick={() => void submit({ outcome: "refuse" })}
          >
            不采用此方案
          </button>
        )}
        {question.free_response && onWriteReply && !answering && (
          <button
            type="button"
            disabled={locked}
            onClick={() => onWriteReply(question.id)}
          >
            填写回答
          </button>
        )}
        {question.researcher_action === "upload_file" && (
          <>
            <FileUpload study={study} disabled={locked} onUploaded={setUploaded} />
            {uploaded && (
              <button
                type="button"
                disabled={locked}
                onClick={() => void submit({
                  outcome: "free_text",
                  text: `已上传本问题所需文件：${uploaded.filename}（文件 ID：${uploaded.id}）`,
                })}
              >
                提交文件作为回答：{uploaded.filename}
              </button>
            )}
          </>
        )}
      </div>
      {!enabled && <small>原背景已变化，回复草稿保留。</small>}
    </section>
  );
}

function SavedSpecification({
  plan,
  research,
}: {
  plan: RelationshipPlan;
  research: string;
}) {
  if (plan.workspace_plan)
    return (
      <ReferenceReading
        research={research}
        snapshot={{
          kind: "plan",
          request: { kind: "plan", plan_id: plan.workspace_plan.id },
          value: plan.workspace_plan,
        }}
      />
    );
  const value = plan.specification;
  return (
    <>
      <h3>已保存方案</h3>
      <p>
        Y：{value.y_id}，事件{" "}
        {Object.entries(value.y_codes).find(([, code]) => code === 1)?.[0]} /
        补集 {Object.entries(value.y_codes).find(([, code]) => code === 0)?.[0]}
      </p>
      <p>X：{predictorIds(value).join("、")}</p>
    </>
  );
}

function ReceiptCard({
  receipt,
  research,
  onOpenJob,
  stop,
  locked,
  deliveryActions,
}: {
  receipt: ResearchActionReceipt;
  research: string;
  onOpenJob?: (job: RelationshipJob) => void;
  stop?: (job: RelationshipJob) => void;
  locked: boolean;
  deliveryActions?: HTMLDivElement | null;
}) {
  const job = useRead(
    receipt.job ? `${research}:${receipt.job.id}` : "",
    (signal) =>
      researchActionsApi
        .job(research, receipt.job!.id, signal)
        .then((value) => {
          if (
            !("kind" in value) ||
            value.research_id !== research ||
            value.id !== receipt.job!.id ||
            value.plan_id !== receipt.plan?.id ||
            value.revision !== receipt.plan?.revision ||
            value.kind !== receipt.job!.kind
          )
            throw new Error("任务状态与原回执不一致；不替换原目标。");
          return value;
        }),
  );
  useEffect(() => {
    if (
      !receipt.job ||
      !job.value ||
      job.error ||
      !["queued", "running"].includes(job.value.status)
    )
      return;
    const timer = setTimeout(job.retry, 1500);
    return () => clearTimeout(timer);
  }, [receipt.job?.id, job.value, job.error]);
  const jobActions = (
    <>
      {job.value &&
        ["queued", "running"].includes(job.value.status) &&
        stop && (
          <button
            type="button"
            disabled={locked}
            onClick={() => stop(job.value!)}
          >
            停止此{job.value.kind === "input" ? "输入准备" : "运行"}
          </button>
        )}
      {job.value && onOpenJob && (
        <button
          type="button"
          className="text-button"
          onClick={() => onOpenJob(job.value!)}
        >
          {job.value.kind === "input"
            ? job.value.status === "ready"
              ? "查看此分析输入"
              : "查看原规格与准备进度"
            : job.value.status === "succeeded"
              ? "打开此原运行结果"
              : "查看原运行进度"}
        </button>
      )}
    </>
  );
  return (
    <article className="research-action-receipt">
      <strong>分析已提交</strong>
      {receipt.job && (
        <>
          {job.value && (
            <span role="status">（{jobLabels[job.value.status]}）</span>
          )}
          <ReadFeedback
            label="动作对应的真实任务状态"
            pending={!job.value && !job.error}
            {...job}
          />
          {job.value?.error && <p role="alert">{job.value.error}</p>}
          {deliveryActions
            ? createPortal(jobActions, deliveryActions)
            : jobActions}
        </>
      )}
      {receipt.plan && (
        <AssistantDetail title={<> 原方案与参数 </>}>
          <SavedSpecification plan={receipt.plan} research={research} />
        </AssistantDetail>
      )}
    </article>
  );
}

export function ResearchActions({
  study,
  task,
  actions,
  followTaskId,
  onFollow,
  onOpenJob,
  onWriteReply,
  answeringQuestionId,
  deliveryActions,
}: {
  deliveryActions?: HTMLDivElement | null;
  study: Study;
  task?: Task;
  actions: Actions;
  followTaskId?: string;
  onFollow: (id: string) => Promise<void>;
  onOpenJob?: (job: RelationshipJob) => void;
  onWriteReply?: (id: string) => void;
  answeringQuestionId?: string;
}) {
  const followed = useRef(new Set<string>());
  const [followError, setFollowError] = useState("");
  const [followTarget, setFollowTarget] = useState<string>();
  const errorRef = useRef<HTMLParagraphElement>(null);
  const error = actions.error || followError;
  useEffect(() => {
    if (error) errorRef.current?.focus();
  }, [error]);
  useEffect(() => {
    followed.current.clear();
    setFollowError("");
  }, [study.server.id]);
  const follow = async (id: string) => {
    followed.current.add(id);
    setFollowTarget(id);
    try {
      await onFollow(id);
      setFollowError("");
    } catch (e) {
      setFollowError(
        `回复／动作已保存，接续任务读取失败：${(e as Error).message}`,
      );
    }
  };
  const last = actions.last;
  const continuation =
    last && "continuation_task_id" in last && last.origin.task_id === task?.id
      ? last.continuation_task_id
      : null;
  useEffect(() => {
    if (continuation && !followed.current.has(continuation))
      void follow(continuation);
  }, [continuation]);
  useEffect(() => {
    if (!task || task.id !== followTaskId) return;
    const receipt = actions.state?.receipts.find(
      (value) =>
        value.origin.task_id === task.id &&
        value.origin.generation === actions.context?.generation,
    );
    if (
      receipt?.continuation_task_id &&
      !followed.current.has(receipt.continuation_task_id)
    )
      void follow(receipt.continuation_task_id);
  }, [actions.state, task?.id, followTaskId]);
  if (!task) return null;
  const questions = actions.state?.questions ?? [];
  const answeredIds = new Set(
    actions.state?.choices.map((choice) => choice.question_id),
  );
  const answered = questions.filter((question) => answeredIds.has(question.id));
  const pending = questions.filter((question) => !answeredIds.has(question.id));
  const renderQuestion = (question: ResearchQuestion) => (
    <QuestionCard
      key={question.id}
      question={question}
      actions={actions}
      study={study}
      onWriteReply={onWriteReply}
      answering={answeringQuestionId === question.id}
      enabled={
        actions.state!.applicable &&
        question.origin.task_id === task.id &&
        question.origin.generation === task.generation
      }
    />
  );
  return (
    <section className="research-actions" aria-label="研究选择与动作">
      <ReadFeedback
        label="原任务的建议与动作"
        pending={actions.loading && !activeTask(task)}
        error={actions.readError}
        retry={actions.refresh}
      />
      {error && (
        <p className="inline-error" role="alert" tabIndex={-1} ref={errorRef}>
          {error}
        </p>
      )}
      {actions.unknown && (
        <button
          disabled={actions.busy}
          onClick={() => void actions.retry().catch(() => {})}
        >
          重试上次提交
        </button>
      )}
      {followError && followTarget && (
        <button onClick={() => void follow(followTarget)}>
          重试读取接续任务
        </button>
      )}
      {pending.length > 0 && (
        <section className="research-pending" aria-label="待你处理">
          {pending.length > 1 && <h3>{pending.length} 项待你处理</h3>}
          <ul className="research-question-list">
            {pending.map((question) => (
              <li key={question.id}>{renderQuestion(question)}</li>
            ))}
          </ul>
        </section>
      )}
      {!!answered.length && (
        <div className="research-answered">{answered.map(renderQuestion)}</div>
      )}
      {actions.state?.receipts.map((receipt) => (
        <ReceiptCard
          key={receipt.id}
          receipt={receipt}
          research={study.server.id}
          deliveryActions={deliveryActions}
          onOpenJob={onOpenJob}
          locked={actions.busy || actions.unknown || !actions.state?.applicable}
          stop={(job) =>
            void actions
              .stop({
                context: { task_id: task.id, generation: task.generation },
                job_id: job.id,
                expected_generation: job.generation,
              })
              .catch(() => {})
          }
        />
      ))}
    </section>
  );
}
