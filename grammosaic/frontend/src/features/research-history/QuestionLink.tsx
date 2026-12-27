import { createContext, useContext, useRef, useState, type FormEvent } from "react";
import { createPortal } from "react-dom";
import { ApiError, operationId } from "../../shared/api/client";
import { workspaceApi, type InquiryItem, type InquiryOverview } from "../../shared/api/workspace";
import type { components } from "../../shared/api/generated";
import { Icon } from "../../shared/Icon";
import { Modal } from "../../shared/Modal";
import { ModalAssistantContext } from "../../shared/ModalAssistant";
import { researchReferenceKey } from "../../shared/ResearchElement";
import { codeTarget, fileReading } from "../evidence/codeLocator";
import { branchesOf, roles, sameFile, type Branch, type Usage } from "./inquiryLayout";
import { supportsQuestionLink } from "./inquiryReadings";
import "./question-link.css";

type Target = components["schemas"]["RecordTarget"];
type Direct = components["schemas"]["DirectOriginal"];
type Role = NonNullable<Usage["role"]>;
type Purpose = Pick<Usage, "role" | "purpose">;
type Links = {
  research: string;
  inquiry?: InquiryOverview | null;
  saved: (item: InquiryItem) => void;
  refresh: () => void;
  open: (id: string) => void;
  history: (id: string) => void;
};

export const QuestionLinks = createContext<Links | null>(null);

export function QuestionHistory({ id }: { id: string }) {
  const links = useContext(QuestionLinks);
  if (!links) return null;
  return <button className="text-button" onClick={() => links.history(id)} type="button">
    <Icon name="history" size={14} />查看本题经过
  </button>;
}

export function CurrentQuestion({ id, close }: { id: string; close: () => void }) {
  const links = useContext(QuestionLinks);
  if (!links?.inquiry || !branchesOf(links.inquiry).some(q => q.id === id)) return null;
  return <button type="button" className="text-button" onClick={() => {
    close();
    links.open(id);
  }}>查看当前问题 →</button>;
}

function attached(q: Branch, target: Target) {
  const key = researchReferenceKey(target);
  return [
    ...(q.content.evidence_uses ?? []).filter(use => researchReferenceKey(use.target) === key),
    ...(q.content.uses ?? []).filter(use => use.table && researchReferenceKey(codeTarget(use.table)) === key),
  ];
}

// A file that belongs to an analysis uses its existing question relationship.
// A raw observation or excerpt can be attached even before any computation.
export function linkContent(overview: InquiryOverview, target: Direct, name: string | undefined,
  base: Branch | undefined, text: string, purpose: Purpose): Branch["content"] {
  const current: Branch["content"] = base?.content ?? {kind: "question", text: text.trim()};
  const table = fileReading(target);
  const producers = table && overview.analyses.filter(a =>
    [...a.tables, ...(a.figures ?? [])].some(f => sameFile(f, table)));
  // The artifact is unambiguous even if several analyses share the same run.
  // Only link an analysis when this selection determines a single owner.
  if (producers?.length === 1) return {
    ...current,
    uses: [...(current.uses ?? []), {analysis_id: producers[0].id, ...purpose, table}],
  };
  return {
    ...current,
    evidence_uses: [...(current.evidence_uses ?? []), {target, ...purpose, title: name}],
  };
}

export function QuestionLink({ target, title, onVisit }: {
  target: Target; title?: string; onVisit?: () => void;
}) {
  const links = useContext(QuestionLinks);
  const [snapshot, setSnapshot] = useState<InquiryOverview>();
  if (!links?.inquiry || !supportsQuestionLink(target)) return null;
  const count = branchesOf(links.inquiry).filter(q => attached(q, target).length).length;
  return <>
    <button type="button" className="text-button question-link-open"
      onClick={() => setSnapshot(links.inquiry ?? undefined)}>
      <Icon name="link" size={14} />{count ? "已关联 " + count + " 题" : "关联问题"}
    </button>
    {snapshot && createPortal(
      <ModalAssistantContext.Provider value={null}>
        <LinkDialog links={links} target={target} title={title} overview={snapshot}
          close={() => setSnapshot(undefined)} onVisit={onVisit} />
      </ModalAssistantContext.Provider>, document.body)}
  </>;
}

function LinkDialog({ links, target, title, overview, close, onVisit }: {
  links: Links; target: Direct; title?: string; overview: InquiryOverview;
  close: () => void; onVisit?: () => void;
}) {
  const questions = branchesOf(overview);
  const existing = questions.filter(q => attached(q, target).length);
  const [selected, choose] = useState(questions.length === 1 ? questions[0].id : questions.length ? "" : "new");
  const [text, setText] = useState("");
  const [role, setRole] = useState<Role | "">("");
  const [purpose, setPurpose] = useState("");
  const [pending, setPending] = useState(false);
  const [conflict, setConflict] = useState(false);
  const [error, setError] = useState("");
  const operation = useRef("");
  const base = questions.find(q => q.id === selected);
  const here = base ? attached(base, target) : [];
  const used = here.some(use => (use.role ?? "") === role);
  const canSave = !pending && !conflict && !used && !!(base || (selected === "new" && text.trim()));
  async function save(event: FormEvent) {
    event.preventDefault();
    event.stopPropagation();
    if (!canSave) return;
    setPending(true);
    operation.current ||= operationId();
    try {
      const item = await workspaceApi.saveInquiry(links.research, {
        operation_id: operation.current, subject_id: base?.id, expected_version: base?.version ?? 0,
        content: linkContent(overview, target, title, base, text, {
          role: role || null, purpose: purpose.trim() || (role ? roles[role] : "留作本题的资料"),
        }),
      });
      links.saved(item);
      close();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        setConflict(true);
        links.refresh();
      }
      setError(e instanceof Error ? e.message : "未能保存关联。");
      setPending(false);
    }
  }
  return <Modal title="关联研究问题" close={pending ? undefined : close} className="question-link">
    <form onSubmit={save} onChange={() => { operation.current = ""; setError(""); }}>
      {title && <strong>{title}</strong>}
      {existing.length > 0 && <div className="linked-questions">
        {existing.map(q => <button className="text-button" type="button" disabled={pending} key={q.id}
          onClick={() => { close(); onVisit?.(); links.open(q.id); }}>
          {q.content.text} <Icon name="arrow-right" size={14} />
        </button>)}
      </div>}
      <fieldset disabled={pending || conflict}>
        {questions.length > 0 && <label>用于哪个问题
          <select value={selected} onChange={e => choose(e.target.value)}>
            <option disabled value="">选择问题</option>
            {questions.map(q => <option value={q.id} key={q.id}>{q.content.text}</option>)}
            <option value="new">新建问题…</option>
          </select>
        </label>}
        {selected === "new" && <label>研究问题
          <input value={text} onChange={e => setText(e.target.value)} required />
        </label>}
        <label>这处资料的作用
          <select value={role} onChange={e => setRole(e.target.value as Role | "")}>
            <option value="">暂不指定</option>
            {Object.entries(roles).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
          </select>
        </label>
        {used ? <p role="status">本题已经关联了这处资料。可另选用途，或在研究图中调整。</p> :
          <label>说明（可选）<input value={purpose} onChange={e => setPurpose(e.target.value)} /></label>}
      </fieldset>
      {error && <p role="alert">{conflict ? "问题已更新。请关闭后重新打开，核对最新内容。" : error}</p>}
      <footer>
        <button type="button" disabled={pending} onClick={close}>取消</button>
        <button type="submit" className="primary" disabled={!canSave}>{pending ? "关联中…" : "保存关联"}</button>
      </footer>
    </form>
  </Modal>;
}
