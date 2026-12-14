import { Wordmark } from "./Wordmark";
import { Icon } from "../shared/Icon";
import { useEffect, useLayoutEffect, useId, useRef, useState } from "react";
import type { RefObject } from "react";
import type { ResearchSummary } from "../shared/api/client";
import { Modal } from "../shared/Modal";
import fieldNotes from "../assets/field-notes.webp";
import { WebSearchPermission } from "../shared/WebSearchPermission";
import "./research-picker.css";

const examples = [
  ["语序与介词", "主宾动和主动宾两类语言中，后置介词各有多常见？按语系比较时，差异还在吗？"],
  ["亲属称谓", "哪些语言用不同的词称呼母亲的兄弟和父亲的兄弟？这些语言集中在哪些地区？"],
  ["声调与音系", "有声调和没有声调的语言，元音数量的分布有什么不同？先看看哪些语言同时有这两项记录。"],
];

type Action = { kind: "create" | "delete" } | { kind: "select"; id: string };

function ResearchChoice({
  research,
  select,
  remove,
  disabled,
  opening,
  current,
  first,
}: {
  research: ResearchSummary;
  select: () => void;
  remove?: (button: HTMLButtonElement) => void;
  disabled: boolean;
  opening: boolean;
  current: boolean;
  first?: RefObject<HTMLButtonElement | null>;
}) {
  const [expanded, setExpanded] = useState(false);
  const [overflowing, setOverflowing] = useState(false);
  const text = useRef<HTMLSpanElement>(null);
  const id = useId();
  const label = research.title || "尚未填写研究问题";
  useEffect(() => {
    const measure = () => {
      if (!expanded && text.current)
        setOverflowing(
          text.current.scrollHeight > text.current.clientHeight + 1,
        );
    };
    measure();
    const observer =
      typeof ResizeObserver === "function"
        ? new ResizeObserver(measure)
        : undefined;
    if (text.current) observer?.observe(text.current);
    window.addEventListener("resize", measure);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [label, expanded]);
  return (
    <article className="picker-row">
      <button
        className="research-choice"
        aria-current={current || undefined}
        title={label}
        disabled={disabled || !research.available}
        onClick={select}
        ref={first}
      >
        <span
          id={id}
          ref={text}
          className={expanded ? "picker-question expanded" : "picker-question"}
        >
          {label}
        </span>
        <small>
          {current && <span className="picker-current">当前研究</span>}
          {opening
            ? "正在打开…"
            : research.updated_at
              ? <time dateTime={research.updated_at}>更新于 {new Date(research.updated_at).toLocaleString("zh-CN", { dateStyle: "medium", timeStyle: "short", hour12: false })}</time>
              : ""}
        </small>
      </button>
      {!research.available && (
        <p className="picker-unavailable" role="note">
          {research.unavailable_reason || "此研究目前无法打开。"}
        </p>
      )}
      <div className="picker-row-actions">
        {overflowing && (
          <button
            type="button"
            className="picker-expand"
            aria-expanded={expanded}
            aria-controls={id}
            disabled={disabled}
            onClick={() => setExpanded((value) => !value)}
          >
            {expanded ? "收起问题" : "展开问题"}
          </button>
        )}
        {remove && (
          <button
            type="button"
            className="picker-delete"
            disabled={disabled}
            aria-label={`删除研究：${research.title}`}
            onClick={(event) => remove(event.currentTarget)}
          >
            <Icon name="trash" size={15} />
          </button>
        )}
      </div>
    </article>
  );
}

export function ResearchPicker({
  items,
  currentId,
  select,
  create,
  close,
  busy,
  remove,
  error,
  clearError,
  pendingQuestion,
  pendingWebSearch,
  webSearchAvailable = true,
}: {
  items: ResearchSummary[];
  currentId?: string;
  select: (research: ResearchSummary) => Promise<void>;
  create: (question: string, allowWeb: boolean) => Promise<void>;
  close?: () => void;
  busy: boolean;
  remove?: (research: ResearchSummary) => Promise<void>;
  error?: string;
  clearError?: () => void;
  pendingQuestion?: string;
  pendingWebSearch?: boolean;
  webSearchAvailable?: boolean;
}) {
  const [creating, setCreating] = useState(
    !!pendingQuestion || items.length === 0,
  );
  const [question, setQuestion] = useState(pendingQuestion ?? "");
  const [allowWeb, setAllowWeb] = useState(pendingWebSearch ?? webSearchAvailable);
  const [query, setQuery] = useState("");
  const [searchShown, setSearchShown] = useState(items.length > 4);
  const [deleting, setDeleting] = useState<ResearchSummary>();
  const [action, setAction] = useState<Action>();
  const [localError, setLocalError] = useState("");
  const pending = useRef(false);
  const input = useRef<HTMLTextAreaElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const firstChoice = useRef<HTMLButtonElement>(null);
  const newButton = useRef<HTMLButtonElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  const deleteOrigin = useRef<HTMLButtonElement>(null);
  const restoreDeletionFocus = useRef(false);
  const errorRef = useRef<HTMLParagraphElement>(null);
  const id = useId();
  const locked = busy || !!action;
  const problem = locked ? "" : error || localError;
  const normalize = (s: string) => s.normalize("NFKC").trim().toLocaleLowerCase();
  const words = normalize(query).split(/\s+/);
  const visible = items.filter((research) => {
    const title = normalize(research.title || "尚未填写研究问题");
    return words.every((word) => title.includes(word));
  });
  const focusList = () =>
    (search.current ?? firstChoice.current ?? newButton.current)?.focus();

  useEffect(() => {
    if (items.length > 4) setSearchShown(true);
  }, [items.length]);

  useEffect(() => {
    // Modal opens before this effect; native showModal otherwise focuses its close button.
    if (creating) input.current?.focus();
    else focusList();
  }, [creating]);
  useEffect(() => {
    if (!deleting && restoreDeletionFocus.current) {
      restoreDeletionFocus.current = false;
      if (deleteOrigin.current?.isConnected) deleteOrigin.current.focus();
      else focusList();
    }
  }, [deleting]);
  useLayoutEffect(() => {
    if (problem) errorRef.current?.focus();
  }, [problem]);

  const run = async (next: Action, work: () => Promise<void>) => {
    if (pending.current || busy) return;
    pending.current = true;
    setAction(next);
    setLocalError("");
    try {
      await work();
    } catch (cause) {
      setLocalError(
        cause instanceof Error ? cause.message : "操作未完成，请重试。",
      );
    } finally {
      pending.current = false;
      setAction(undefined);
    }
  };
  const feedback = problem && (
    <p className="picker-error" role="alert" tabIndex={-1} ref={errorRef}>
      {problem}
    </p>
  );
  const changeMode = (next: boolean) => {
    if (pending.current || busy) return;
    setLocalError("");
    clearError?.();
    setCreating(next);
  };
  const cancelDeletion = () => {
    setLocalError("");
    clearError?.();
    restoreDeletionFocus.current = true;
    setDeleting(undefined);
  };
  return (
    <>
      <Modal
        className="research-picker-dialog"
        title={creating ? "新研究" : "我的研究"}
        headingContent={<>
          <div className="picker-imprint" aria-hidden="true"><Wordmark /></div>
          {!creating && <div className="picker-heading-actions">
            <span aria-live="polite">{query.trim() ? `${visible.length} / ` : ""}{items.length} 项研究</span>
            <button type="button" className="primary" ref={newButton}
              disabled={locked} onClick={() => changeMode(true)}><Icon name="plus" size={15} />新建研究</button>
          </div>}
        </>}
        close={locked || deleting ? undefined : close}
      >
        {creating ? (
          <form
            className="research-picker picker-create"
            aria-busy={locked}
            onSubmit={(event) => {
              event.preventDefault();
              if (question.trim())
                void run({ kind: "create" }, () => create(question.trim(), allowWeb && webSearchAvailable));
            }}
          >
            <div className="picker-scroll">
              {!deleting && feedback}
              <div className="picker-question-field">
                <div className="picker-question-heading">
                  <label htmlFor={id + "-question"}>你想研究什么问题？</label>
                  <img src={fieldNotes} alt="" />
                </div>
                <textarea
                  id={id + "-question"}
                  ref={input}
                  required
                  placeholder="写下想比较的语言现象、研究范围，或需要核对的判断。"
                  maxLength={20000}
                  value={question}
                  onChange={(event) => {
                    if (!pendingQuestion) setQuestion(event.target.value);
                  }}
                  disabled={locked}
                  readOnly={!!pendingQuestion}
                  aria-describedby={id + "-hint"}
                />
                {!pendingQuestion && (!question.trim() || examples.some(([, text]) => question === text)) && (
                  <div className="picker-examples" role="group" aria-label="填入研究问题示例">
                    <span>填入示例</span>
                    {examples.map(([label, text]) => (
                      <button key={label} type="button" title={text} disabled={locked}
                        aria-pressed={question === text} onClick={() => {
                          setQuestion(text);
                          input.current?.focus();
                        }}>{label}</button>
                    ))}
                  </div>
                )}
                <small id={id + "-hint"}>可以先修改问题。点击「开始研究」创建研究并将问题发给助手。</small>
                {pendingQuestion && !locked && (
                  <p className="picker-pending-note" role="status">
                    前一次创建结果尚未确认，请用原问题重试后再编辑。
                  </p>
                )}
              </div>
            </div>
            <footer className="picker-footer">
              <button
                type="submit"
                className="primary"
                disabled={locked || !question.trim()}
              >
                {locked
                  ? "正在创建…"
                  : pendingQuestion
                    ? "重试创建"
                    : "开始研究"}
              </button>
              {items.length > 0 && (
                <button
                  type="button"
                  disabled={locked}
                  onClick={() => changeMode(false)}
                >
                  返回已有研究
                </button>
              )}
              <WebSearchPermission enabled={allowWeb} available={webSearchAvailable}
                locked={locked || !!pendingQuestion} change={setAllowWeb} />
              {locked && (
                <span className="picker-progress" role="status">
                  正在创建研究，请稍候。
                </span>
              )}
            </footer>
          </form>
        ) : (
          <div className="research-picker" aria-busy={locked}>
            {(searchShown || items.length > 4) && (
              <div className="picker-tools">
                <input
                  className="picker-search"
                  ref={search}
                  aria-label="查找研究"
                  placeholder="查找研究问题…"
                  value={query}
                  disabled={locked}
                  onChange={(event) => setQuery(event.target.value)}
                />
              </div>
            )}
            <div className="picker-scroll">
              {!deleting && feedback}
              <div className="picker-list">
                {visible.map((research, index) => (
                  <ResearchChoice
                    key={research.id}
                    research={research}
                    current={research.id === currentId}
                    first={index === 0 ? firstChoice : undefined}
                    disabled={locked}
                    opening={
                      action?.kind === "select" && action.id === research.id
                    }
                    select={() =>
                      void run({ kind: "select", id: research.id }, () =>
                        select(research),
                      )
                    }
                    remove={
                      remove
                        ? (button) => {
                            if (!pending.current && !busy) {
                              deleteOrigin.current = button;
                              setLocalError("");
                              clearError?.();
                              setDeleting(research);
                            }
                          }
                        : undefined
                    }
                  />
                ))}
              </div>
              {visible.length === 0 && (
                <div className="picker-no-match">
                  <p>
                    {items.length
                      ? "没有匹配的研究"
                      : "还没有研究，从研究问题开始。"}
                  </p>
                  {query && (
                    <button
                      type="button"
                      disabled={locked}
                      onClick={() => {
                        setQuery("");
                        search.current?.focus();
                      }}
                    >
                      清空搜索
                    </button>
                  )}
                </div>
              )}
            </div>
            {action?.kind === "select" && (
              <footer className="picker-footer">
                <span role="status">正在打开选中的研究…</span>
              </footer>
            )}
          </div>
        )}
      </Modal>
      {deleting && (
        <Modal
          className="research-picker-dialog picker-delete-dialog"
          title="删除研究"
          close={locked ? undefined : cancelDeletion}
          initialFocusRef={cancel}
        >
          <div className="picker-confirm" aria-busy={locked}>
            <div className="picker-scroll">
              {feedback}
              <p>
                删除后，你将无法在工作台中恢复这项研究及其任务、分析计划、结果和报告。
              </p>
              <blockquote>{deleting.title}</blockquote>
              <p>服务器上的计算文件和备份中可能仍有副本。</p>
            </div>
            <footer className="picker-footer">
              <button
                type="button"
                ref={cancel}
                disabled={locked}
                onClick={cancelDeletion}
              >
                取消
              </button>
              <button
                type="button"
                className="danger"
                disabled={locked}
                onClick={() =>
                  void run({ kind: "delete" }, async () => {
                    await remove?.(deleting);
                    restoreDeletionFocus.current = true;
                    setDeleting(undefined);
                  })
                }
              >
                {locked ? "正在删除…" : "确认删除"}
              </button>
              {locked && (
                <span className="picker-progress" role="status">
                  正在删除研究，请稍候。
                </span>
              )}
            </footer>
          </div>
        </Modal>
      )}
    </>
  );
}
