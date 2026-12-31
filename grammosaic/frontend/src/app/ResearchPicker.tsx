import { DraftSettings, useBrowserDrafts } from "../shared/browserDrafts";
import { StartFiles } from "./StartFiles";
import type { ResearchStart, StagedFile } from "./researchStart";
import { Wordmark } from "./Wordmark";
import { Icon } from "../shared/Icon";
import { useEffect, useLayoutEffect, useId, useMemo, useRef, useState } from "react";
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
const studyTitle = (item: ResearchSummary) => item.title || "尚未填写研究问题";
const updatedTime = (item: ResearchSummary, precise: boolean) => item.updated_at &&
  new Date(item.updated_at).toLocaleString("zh-CN", {
    dateStyle: "medium", timeStyle: precise ? "medium" : "short", hour12: false,
  });
const updated = (item: ResearchSummary, precise: boolean) => item.updated_at &&
  <time dateTime={item.updated_at}>更新于 {updatedTime(item, precise)}</time>;

// Use only the existing directory summaries. The distinguishing clue must
// remain the same when a search temporarily hides the other study.
function duplicateHints(items: ResearchSummary[]) {
  const groups = new Map<string, ResearchSummary[]>();
  for (const item of items) {
    const title = normalize(studyTitle(item));
    if (!groups.has(title)) groups.set(title, []);
    groups.get(title)!.push(item);
  }
  const hints = new Map<string, string>();
  for (const [title, group] of groups) {
    if (group.length < 2) continue;
    const owners = new Map<string, string | null>();
    const labels = group.map(item => {
      const options = new Map<string, string>();
      for (const [kind, values] of [
        ["问题", item.questions], ["报告", item.report_titles], ["文件", item.file_names],
      ] as const) {
        for (const value of values ?? []) {
          const key = normalize(value);
          if (!key || key === title || options.has(key)) continue;
          options.set(key, `${kind}　${value}`);
          owners.set(key, owners.has(key) ? null : item.id);
        }
      }
      return options;
    });
    const stamps = group.map(item => updatedTime(item, true));
    group.forEach(({ id }, i) => {
      const unique = [...labels[i]].find(([key]) => owners.get(key) === id);
      if (unique) {
        hints.set(id, unique[1]);
        return;
      }
      const stamp = stamps[i];
      if (stamp && stamps.indexOf(stamp) === stamps.lastIndexOf(stamp)) {
        hints.set(id, "");
        return;
      }
      let size = 6;
      while (size < id.length && group.some(other =>
        other.id !== id && other.id.slice(-size) === id.slice(-size)
      )) size++;
      hints.set(id, "研究编号　" + id.slice(-size));
    });
  }
  return hints;
}

function availabilityNote(research: ResearchSummary) {
  if (research.available) return;
  if (research.unavailable_reason) return research.unavailable_reason;
  return research.available === false ? "当前版本无法打开。" : "暂时未能确认，点击研究重试。";
}

function searchStudies(items: ResearchSummary[], query: string) {
  const words = normalize(query).split(/\s+/).filter(Boolean);
  return items.flatMap((research) => {
    const title = normalize(studyTitle(research));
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
  hint,
  select,
  remove,
  disabled,
  opening,
  current,
  first,
  notice,
  sharedNoticeId,
}: {
  research: ResearchSummary;
  matches: string[];
  hint?: string;
  select: () => void;
  remove?: (button: HTMLButtonElement) => void;
  disabled: boolean;
  opening: boolean;
  current: boolean;
  first?: RefObject<HTMLButtonElement | null>;
  notice?: string;
  sharedNoticeId?: string;
}) {
  const [expanded, setExpanded] = useState(false);
  const [overflowing, setOverflowing] = useState(false);
  const text = useRef<HTMLSpanElement>(null);
  const id = useId();
  const label = studyTitle(research);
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
    <article className="picker-row" data-unreadable={research.available === false || undefined}>
      <button
        className="research-choice"
        id={id + "-choice"}
        aria-current={current || undefined}
        aria-describedby={notice ? id + "-notice" : sharedNoticeId}
        title={label}
        disabled={disabled || research.available === false}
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
        {hint && !matches.includes(hint) && <span className="picker-hint" title={hint}>{hint}</span>}
        <small>
          {current && <span className="picker-current">当前研究</span>}
          {opening
            ? <span role="status">正在打开…</span>
            : updated(research, hint !== undefined)}
        </small>
      </button>
      {notice && <p id={id + "-notice"} className="picker-unavailable" role="note">{notice}</p>}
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
            aria-label={`删除研究：${label}`}
            aria-describedby={hint !== undefined ? id + "-choice" : undefined}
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
  removedElsewhere,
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
  removedElsewhere?: boolean;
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
  const hadPlan = useRef(planned);
  const [creating, setCreating] = useState(
    planned || items.length === 0,
  );
  const [question, setQuestion] = useState(pendingQuestion ?? local?.question ?? "");
  const [initialWeb, setAllowWeb] = useState(pendingWebSearch ?? local?.web ?? webSearchAvailable);
  const allowWeb = plan?.retry?.web ?? initialWeb;
  const canRevise = plan?.retry && !plan.submission;
  const edited = useRef(false);
  useLayoutEffect(() => {
    if (!edited.current || planned) return;
    edited.current = false;
    book?.write("interest","",question || staged.length || allowWeb !== webSearchAvailable
      ? {question,web:allowWeb,files:staged} : undefined);
  }, [staged,question,allowWeb,planned,book,webSearchAvailable]);
  const [query, setQuery] = useState("");
  const hints = useMemo(() => duplicateHints(items), [items]);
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
  useLayoutEffect(() => {
    // Another window may have removed the study behind either dialog.
    if (deleting && !items.some((item) => item.id === deleting.id)) {
      restoreDeletionFocus.current = true;
      setDeleting(undefined);
      setLocalError("");
    }
    if (hadPlan.current && !planned) {
      edited.current = false;
      setQuestion("");
      setStaged([]);
      setAllowWeb(webSearchAvailable);
    }
    hadPlan.current = planned;
  }, [deleting, items, planned, webSearchAvailable]);
  const problem = locked ? "" : error || localError;
  const visible = searchStudies(items, query);
  // Keep each group's source order. An unconfirmed study can still be retried.
  const selectable = visible.filter(({ research }) => research.available !== false);
  const unavailable = visible.filter(({ research }) => research.available === false);
  const firstReason = unavailable.length ? availabilityNote(unavailable[0].research) : undefined;
  const commonNotice = unavailable.length > 1 && unavailable.every(
    ({ research }) => availabilityNote(research) === firstReason,
  ) ? firstReason : undefined;
  const searchable = items.length > 4 || items.some((item) =>
    item.file_names?.length || item.report_titles?.length ||
    item.questions?.some((text) => text !== item.title));
  const focusList = () => {
    const onlyUnreadable = !selectable.length && unavailable.length > 0;
    const target = onlyUnreadable ? newButton.current : search.current ?? firstChoice.current;
    (target ?? newButton.current)?.focus();
  };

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
    <p className="picker-error" id={id + "-error"} role="alert" tabIndex={-1} ref={errorRef}>
      {problem}
    </p>
  );
  const showExamples = !files.length && (!question.trim() || examples.some(([, text]) => question === text));
  // File bytes cannot survive a reload. Confirm the original creation first,
  // then let the researcher pick the files again under that same research id.
  const confirmingCreation = !!plan && !plan.id && !plan.create.start_discussion;
  const canStart = confirmingCreation || (ready && (!!question.trim() || !!files.length));
  const blank = !planned && !files.length && !question.trim();
  const primary = confirmingCreation ? "核对创建结果" : plan?.submission ? "核对提问" :
    canRevise && plan.retry?.version == null ? "核对当前设置" : plan?.id && files.some(f => !f.saved) ?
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
  const renderChoice = (item: (typeof visible)[number]) => {
    const { research, matches } = item;
    const reason = availabilityNote(research);
    const sharedNoticeId = reason && reason === problem
      ? id + "-error"
      : commonNotice && research.available === false ? id + "-unavailable" : undefined;
    return (
      <ResearchChoice
        key={research.id}
        matches={matches}
        hint={hints.get(research.id)}
        research={research}
        current={research.id === currentId}
        notice={sharedNoticeId ? undefined : reason}
        sharedNoticeId={sharedNoticeId}
        first={item === selectable[0] ? firstChoice : undefined}
        disabled={locked}
        opening={action?.kind === "select" && action.id === research.id}
        select={() => {
          if (close && research.id === currentId) return close();
          void run({ kind: "select", id: research.id }, () => select(research));
        }}
        remove={remove ? (button) => {
          if (pending.current || busy) return;
          deleteOrigin.current = button;
          setLocalError("");
          clearError?.();
          setDeleting(research);
        } : undefined}
      />
    );
  };
  return (
    <>
      <Modal
        className={close ? "research-picker-dialog" : "research-picker-dialog picker-home"}
        title={creating ? "新研究" : "我的研究"}
        headingContent={<>
          {removedElsewhere ? (
            <span className="picker-unsent" role="status">刚才打开的研究已在其他窗口或设备删除。</span>
          ) : unsentMessage && close ? (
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
                    <p id={id + "-hint"}>可以写下想核实的判断，也可以先进入工作台查找资料。</p>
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
                    if (canRevise) {
                      setQuestion(event.target.value);
                      onUpdatePlan?.({ ...plan, retry: { ...plan.retry, question: event.target.value } });
                    } else if (!planned) {edited.current=true;setQuestion(event.target.value);}
                  }}
                  disabled={locked}
                  readOnly={planned && !canRevise}
                  aria-describedby={id + "-hint"}
                />
                {canRevise && (
                  <p className="picker-pending-note" role="status">
                    {plan.retry?.version == null
                      ? "原提问未发送。请重新核对研究设置，或只打开已创建的研究。"
                      : `当前研究第 ${plan.retry.version} 版，网页搜索${allowWeb && webSearchAvailable ? "已开启" : "已关闭"}。可修改提问，已登记的材料仍保留在研究中。`}
                  </p>
                )}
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
              {blank ? <button type="button" className="primary" disabled={locked}
                onClick={() => void run({kind:"create"}, () => create("", allowWeb && webSearchAvailable))}>
                先进入工作台<Icon name="arrow-right" size={16} />
              </button> : <button
                type="submit"
                className="primary"
                disabled={locked || !canStart}
              >
                {locked ? "正在处理…" : <>{primary}<Icon name="arrow-right" size={16} /></>}
              </button>}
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
                  placeholder="查找研究名称、问题、文件名或报告标题"
                  value={query}
                  disabled={locked}
                  onChange={(event) => setQuery(event.target.value)}
                />
              </div>
            )}
            <div className="picker-scroll">
              {!deleting && feedback}
              <div className="picker-list">
                {selectable.map(renderChoice)}
                {commonNotice && commonNotice !== problem && (
                  <p className="picker-unavailable" role="note" id={id + "-unavailable"}>
                    以下 {unavailable.length} 项研究<span>{commonNotice}</span>
                  </p>
                )}
                {unavailable.map(renderChoice)}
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
              <blockquote>{studyTitle(deleting)}</blockquote>
              {hints.has(deleting.id) && <>
                {hints.get(deleting.id) && <p>{hints.get(deleting.id)}</p>}
                {updated(deleting, true)}
              </>}
              <p>对话、上传资料、分析结果和报告将一并删除，无法在工作台中恢复。</p>
              <details>
                <summary>哪些副本会保留？</summary>
                <p>删除成功后，原链接失效。系统会清理解压文件、索引、脚本、计算文件和本地助手记录，同时清除本浏览器里的研究草稿。</p>
                <p>已下载或另存的文件仍会保留。其他设备须联网并刷新工作台才能清除草稿。已发送给模型或外部服务的内容无法撤回。已有备份可能含有副本，恢复时仍会排除这项研究。</p>
              </details>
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
