import { DraftSettings, useBrowserDrafts } from "../shared/browserDrafts";
import { StartFiles } from "./StartFiles";
import type { ResearchStart, StagedFile } from "./researchStart";
import { Wordmark } from "./Wordmark";
import { Icon } from "../shared/Icon";
import { useEffect, useLayoutEffect, useId, useRef, useState } from "react";
import type { RefObject } from "react";
import type { ResearchSummary } from "../shared/api/client";
import { Modal } from "../shared/Modal";
import fieldJournal from "../assets/field-journal.svg";
import { WebSearchPermission } from "../shared/WebSearchPermission";
import "./research-picker.css";

const examples = [
  ["语序与介词", "主宾动和主动宾两类语言中，后置介词各有多常见？按语系比较时，差异还在吗？"],
  ["亲属称谓", "哪些语言用不同的词称呼母亲的兄弟和父亲的兄弟？这些语言集中在哪些地区？"],
  ["声调与音系", "有声调和没有声调的语言，元音数量的分布有什么不同？先看看哪些语言同时有这两项记录。"],
];

type Action = { kind: "create" | "delete" } | { kind: "select"; id: string };

const normalize = (s: string) => s.normalize("NFKC").trim().toLocaleLowerCase();

function searchStudies(items: ResearchSummary[], query: string) {
  const words = normalize(query).split(/\s+/).filter(Boolean);
  return items.flatMap((research) => {
    const title = normalize(research.title || "尚未填写研究问题");
    let remaining = words.filter((word) => !title.includes(word));
    const matches: string[] = [];
    for (const [kind, labels] of [
      ["文件", research.file_names], ["报告", research.report_titles], ["问题", research.questions],
    ] as const) {
      if (!remaining.length) break;
      for (const label of labels ?? []) {
        const normalized = normalize(label);
        const next = remaining.filter((word) => !normalized.includes(word));
        if (remaining.length !== next.length) matches.push(`${kind}　${label}`);
        remaining = next;
        if (!remaining.length) break;
      }
    }
    return remaining.length ? [] : [{ research, matches }];
  });
}

function ResearchChoice({
  research,
  matches,
  select,
  remove,
  disabled,
  opening,
  current,
  first,
}: {
  research: ResearchSummary;
  matches: string[];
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
        {matches.map((match) => (
          <span className="picker-match" key={match} title={match}>{match}</span>
        ))}
        <small>
          {current && <span className="picker-current">当前研究</span>}
          {opening
            ? <span role="status">正在打开…</span>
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
  unsentMessage,
  select,
  create,
  close,
  busy,
  remove,
  error,
  clearError,
  pendingQuestion,
  pendingWebSearch,
  plan,
  onUpdatePlan,
  openStarted,
  status,
  webSearchAvailable = true,
}: {
  items: ResearchSummary[];
  currentId?: string;
  unsentMessage?: boolean;
  select: (research: ResearchSummary) => Promise<void>;
  create: (question: string, allowWeb: boolean, files?: StagedFile[]) => Promise<void>;
  plan?: ResearchStart;
  onUpdatePlan?: (plan: ResearchStart) => void;
  openStarted?: () => Promise<void>;
  status?: string;
  close?: () => void;
  busy: boolean;
  remove?: (research: ResearchSummary) => Promise<void>;
  error?: string;
  clearError?: () => void;
  pendingQuestion?: string;
  pendingWebSearch?: boolean;
  webSearchAvailable?: boolean;
}) {
  const {book, status:storage} = useBrowserDrafts();
  const [local] = useState(() => book?.read<{question:string; web:boolean; files:StagedFile[]}>("interest"));
  const [staged, setStaged] = useState<StagedFile[]>(local?.files ?? []);
  const files = plan?.files ?? staged;
  const saved = files.some(f => !!f.saved);
  const ready = !files.some(f => !f.file && !f.saved);
  const planned = !!plan || !!pendingQuestion;
  const [creating, setCreating] = useState(
    planned || items.length === 0,
  );
  const [question, setQuestion] = useState(pendingQuestion ?? local?.question ?? "");
  const [allowWeb, setAllowWeb] = useState(pendingWebSearch ?? local?.web ?? webSearchAvailable);
  const edited = useRef(false);
  useLayoutEffect(() => {
    if (!edited.current || planned) return;
    edited.current = false;
    book?.write("interest","",question || staged.length || allowWeb !== webSearchAvailable
      ? {question,web:allowWeb,files:staged} : undefined);
  }, [staged,question,allowWeb,planned,book,webSearchAvailable]);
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
  const visible = searchStudies(items, query);
  const searchable = items.length > 4 || items.some((item) =>
    item.file_names?.length || item.report_titles?.length ||
    item.questions?.some((text) => text !== item.title));
  const focusList = () =>
    (search.current ?? firstChoice.current ?? newButton.current)?.focus();

  useEffect(() => {
    if (searchable) setSearchShown(true);
  }, [items.length]);

  useEffect(() => {
    // Modal opens before this effect; native showModal otherwise focuses its close button.
    if (creating) input.current?.focus();
    else focusList();
  }, [creating]);
  useLayoutEffect(() => {
    // A refresh can keep the list disabled beyond the dialog's last commit.
    if (!deleting && !locked && restoreDeletionFocus.current) {
      restoreDeletionFocus.current = false;
      if (deleteOrigin.current?.isConnected) deleteOrigin.current.focus();
      else focusList();
    }
  }, [deleting, locked]);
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
  const showExamples = !files.length && (!question.trim() || examples.some(([, text]) => question === text));
  // File bytes cannot survive a reload. Confirm the original creation first,
  // then let the researcher pick the files again under that same research id.
  const confirmingCreation = !!plan && !plan.id && !plan.create.start_discussion;
  const canStart = confirmingCreation || (ready && (!!question.trim() || !!files.length));
  const primary = confirmingCreation ? "核对创建结果" : plan?.submission ? "核对提问" : plan?.id && files.some(f => !f.saved) ?
    "重试未确认的文件" : files.length ? question.trim() ? saved ? "用已登记材料提问" : "连同材料提问" : "先看材料" :
    planned ? "重试创建" : "开始研究";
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
        className={close ? "research-picker-dialog" : "research-picker-dialog picker-home"}
        title={creating ? "新研究" : "我的研究"}
        headingContent={<>
          {unsentMessage && close ? (
            <div className="picker-unsent" role="status">
              {storage==="enabled" ? "未发送的消息保留在本机。" : "切换或新建研究会清除未发送的消息。"}
              <button type="button" className="text-button" disabled={locked} onClick={close}>返回继续写</button>
            </div>
          ) : <div className="picker-imprint" aria-hidden="true"><Wordmark /></div>}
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
              if (canStart) void run({kind: "create"}, () =>
                files.length ? create(question.trim(), allowWeb && webSearchAvailable, files) :
                  create(question.trim(), allowWeb && webSearchAvailable));
            }}
          >
            <div className="picker-scroll">
              {!deleting && feedback}
              {storage==="unavailable" && <p className="draft-restored" role="status">请在关闭页面前复制问题，本机无法保存。</p>}
              {local && !planned && (question || staged.length>0) && <p className="draft-restored" role="status">
                已恢复本机草稿，尚未发送。{!ready && "请重新选择未上传的文件。"}
              </p>}
              <div className="picker-question-field">
                <div className="picker-question-heading">
                  <div>
                    <label htmlFor={id + "-question"}>你想研究什么问题？</label>
                    <p id={id + "-hint"}>可以先说说你观察到的现象，或想核实的判断。</p>
                  </div>
                  <img src={fieldJournal} alt="" width="480" height="198" />
                </div>
                <textarea
                  id={id + "-question"}
                  ref={input}
                  placeholder="写下你的问题…"
                  maxLength={20000}
                  value={question}
                  onChange={(event) => {
                    if (!planned) {edited.current=true;setQuestion(event.target.value);}
                  }}
                  disabled={locked}
                  readOnly={planned}
                  aria-describedby={id + "-hint"}
                />
                {!planned && (showExamples ? (
                  <div className="picker-examples" role="group" aria-label="填入研究问题示例">
                    <span>填入示例</span>
                    {examples.map(([label, text]) => (
                      <button key={label} type="button" title={text} disabled={locked}
                        aria-pressed={question === text} onClick={() => {
                          edited.current = true;
                          setQuestion(text);
                          input.current?.focus();
                        }}>{label}</button>
                    ))}
                  </div>
                ) : !files.length && (
                  <small>点击「开始研究」后，问题会发给助手。</small>
                ))}
                {(!planned || (plan && !plan.create.start_discussion)) &&
                  <StartFiles files={files} pending={planned} question={!!question.trim()} web={allowWeb && webSearchAvailable}
                    disabled={locked || !!plan?.submission || (planned && !plan?.id)}
                    update={added => {
                      setLocalError("");
                      clearError?.();
                      if (plan) onUpdatePlan?.({...plan,files:added});
                      else {edited.current=true;setStaged(added);}
                    }} />}
                {planned && !plan?.id && !locked && (
                  <p className="picker-pending-note" role="status">
                    {confirmingCreation ? (ready
                      ? "将核对原来的创建请求，再继续保存材料。"
                      : "请先核对研究是否已创建，再重新选择文件。")
                      : "前一次创建结果尚未确认，请用原问题重试后再编辑。"}
                  </p>
                )}
              </div>
            </div>
            <footer className="picker-footer">
              <button
                type="submit"
                className="primary"
                disabled={locked || !canStart}
              >
                {locked ? "正在处理…" : <>{primary}<Icon name="arrow-right" size={16} /></>}
              </button>
              {plan?.id && !plan.submission && openStarted &&
                <button type="button" disabled={locked} onClick={() => void run({kind:"create"}, openStarted)}>
                  只打开研究
                </button>}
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
                locked={locked || planned} change={value=>{edited.current=true;setAllowWeb(value);}} />
              {book && <DraftSettings compact/>}
              {locked && (
                <span className="picker-progress" role="status">
                  {status || "正在创建研究，请稍候。"}
                </span>
              )}
            </footer>
          </form>
        ) : (
          <div className="research-picker" aria-busy={locked}>
            {(searchShown || searchable) && (
              <div className="picker-tools">
                <input
                  className="picker-search"
                  ref={search}
                  aria-label="查找研究"
                  placeholder="查找研究问题、文件名或报告标题"
                  value={query}
                  disabled={locked}
                  onChange={(event) => setQuery(event.target.value)}
                />
              </div>
            )}
            <div className="picker-scroll">
              {!deleting && feedback}
              <div className="picker-list">
                {visible.map(({ research, matches }, index) => (
                  <ResearchChoice
                    key={research.id}
                    matches={matches}
                    research={research}
                    current={research.id === currentId}
                    first={index === 0 ? firstChoice : undefined}
                    disabled={locked}
                    opening={
                      action?.kind === "select" && action.id === research.id
                    }
                    select={() => {
                      if (close && research.id === currentId) return close();
                      void run({ kind: "select", id: research.id }, () => select(research));
                    }}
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
                <div className="picker-no-match" role="status">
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
              <p>系统会清理本研究的上传文件、计算文件和本地助手记录。备份按期清理，恢复备份时仍会排除这项研究。</p>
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
