import { useEffect, useRef, useState } from "react";
import {
  type ResearchQuestion,
} from "../../shared/api/researchActions";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { Icon } from "../../shared/Icon";
import type { Study } from "../../shared/study";
import { activeTask, type Task } from "./taskState";
import type { ResearchActions as Actions } from "./useResearchActions";
import "./research-actions.css";
import { DiscussionFiles } from "../files/DiscussionFiles";
import type { DraftAddition } from "../files/discussionFiles";

type WriteReply = (id: string, addition?: DraftAddition) => void;

export function AttachFile({
  study, target, disabled, onAdd,
}: {
  study: Study;
  target: "message" | "answer" | "question";
  disabled: boolean;
  onAdd: (addition: DraftAddition) => void;
}) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const inQuestion = target === "question";
  return <>
    <button ref={trigger} type="button" disabled={disabled} onClick={() => setOpen(true)}
      className={inQuestion ? undefined : "attach-message"}
      aria-label={inQuestion ? undefined : "附文件"}
      title={inQuestion ? undefined : target === "answer" ? "给这条回答附文件" : "给这条消息附文件"}>
      {inQuestion ? "上传或选择文件" : <Icon name="clip" size={17} />}
    </button>
    {open && <DiscussionFiles study={study} answering={target !== "message"}
      host={trigger.current?.ownerDocument.body} onAdd={onAdd} close={() => setOpen(false)} />}
  </>;
}

export function unansweredQuestions(state: Actions["state"], task?: Task) {
  if (!task || !state) return [];
  const answered = new Set(state.choices.map(choice => choice.question_id));
  return state.questions.filter(question => question.origin.task_id === task.id &&
    question.origin.generation === task.generation && !answered.has(question.id));
}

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
  onWriteReply?: WriteReply;
}) {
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
              option.recommended_reason !== option.reason) ? (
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
        {enabled && onWriteReply && !answering && <>
          <button
            type="button"
            disabled={locked}
            onClick={() => onWriteReply(question.id)}
          >
            填写回答
          </button>
          {question.researcher_action === "upload_file" && (
            <AttachFile study={study} target="question" disabled={locked}
              onAdd={addition => onWriteReply(question.id, addition)} />
          )}
        </>}
      </div>
      {!enabled && answering && <small>原背景已变化，回复草稿保留。</small>}
    </section>
  );
}

export function ResearchActions({
  study,
  task,
  actions,
  followTaskId,
  onFollow,
  onWriteReply,
  answeringQuestionId,
}: {
  study: Study;
  task?: Task;
  actions: Actions;
  followTaskId?: string;
  onFollow: (id: string) => Promise<void>;
  onWriteReply?: WriteReply;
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
    const receipt = actions.state?.choices.find(
      (value) => value.continuation_task_id &&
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
  const unanswered = unansweredQuestions(actions.state, task);
  const pending = actions.state?.applicable ? unanswered : [];
  const archived = questions.filter(question => !answeredIds.has(question.id) && !unanswered.includes(question));
  const blocking = pending.find(question => question.blocking);
  const loading = actions.loading && !activeTask(task);
  if (!questions.length && !loading && !actions.readError && !error && !actions.unknown) return null;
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
      {(loading || actions.readError) && <ReadFeedback
        label="原任务的建议与动作"
        pending={loading}
        error={actions.readError}
        retry={actions.refresh}
      />}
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
      {unanswered.length > 0 && (
        <section className="research-pending" aria-label={pending.length ? "待你处理" : "已结束的提问"}>
          <details>
            <summary>{blocking && task.status === "waiting_for_input" && pending.length === 1
              ? <><span className="pending-reason">{blocking.question}</span><span className="pending-close">收起问题</span></>
              : pending.length ? `${pending.length} 项待回答${blocking ? "" : "，可稍后补充"}`
              : "原提问已不能提交"}</summary>
            <ul className="research-question-list">
              {unanswered.map((question) => (
                <li key={question.id}>{renderQuestion(question)}</li>
              ))}
            </ul>
          </details>
          {blocking && task.status === "waiting_for_input" && pending.length > 1 && (
            <p className="pending-reason">其中有 {pending.filter(question => question.blocking).length} 项需要先确认。</p>
          )}
        </section>
      )}
      {!!answered.length && (
        <details className="research-answered">
          <summary>已回答 {answered.length} 项</summary>
          {answered.map(renderQuestion)}
        </details>
      )}
      {!!archived.length && (
        <details className="research-answered">
          <summary>已结束的提问（{archived.length}）</summary>
          {archived.map(renderQuestion)}
        </details>
      )}
    </section>
  );
}
