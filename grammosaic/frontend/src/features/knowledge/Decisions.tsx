import { useState, type FormEvent } from "react";
import { operationId, request } from "../../shared/api/client";
import { useObjectRead } from "../../shared/useObjectRead";
import { ReadFeedback } from "../../shared/ReadFeedback";
import {
  base,
  changed,
  type Edition,
  type S,
  type Target,
  type Summary,
} from "./editions";

type Props = {
  entry: Edition;
  research: string;
  selection?: Target;
  select: (t: Target) => void;
};
type Editor = Props & { complete: (outcome: string) => void };
type Decision = S["QuestionChange"] & {
  decision: S["KnowledgeChoice"];
  edition?: Summary;
};
type Questions = {
  questions: {
    id: string;
    question: string;
    version: number;
    uses: Decision[];
  }[];
};

function Uses({
  questions,
  entry,
  select,
}: Pick<Props, "entry" | "select"> & Questions) {
  const rows = [];
  for (const { question, uses } of questions) {
    for (const { id, edition, decision, reason } of uses) {
      if (edition && edition.series === entry.series) {
        rows.push({ id, question, edition, purpose: decision.purpose, reason });
      }
    }
  }
  if (!rows.length) return <small>目前没有研究问题采用这份笔记。</small>;
  return (
    <ul className="reading-uses" aria-label="各问题采用的版本">
      {rows.map(({ id, question, edition, purpose, reason }) => (
        <li key={id}>
          <span>{question}</span>
          <small>
            {edition.id === entry.id ? (
              <>采用本版（第 {edition.revision} 版）</>
            ) : edition.target ? (
              <button
                type="button"
                className="text-button"
                onClick={() => select(edition.target!)}
              >
                查看采用的第 {edition.revision} 版
              </button>
            ) : (
              <>采用第 {edition.revision} 版</>
            )}
          </small>
          <details>
            <summary>用于{purpose}　查看依据</summary>
            <p>{reason}</p>
          </details>
        </li>
      ))}
    </ul>
  );
}

function Adopt({ entry, research, select, complete }: Editor) {
  const read = useObjectRead(research, (signal) =>
    request<Questions>(base(research) + "/choices", { signal }),
  );
  const questions = read.value?.questions ?? [];
  const [which, setQuestion] = useState("");
  const question = which
    ? questions.find((x) => x.id === which)
    : questions.length === 1
      ? questions[0]
      : undefined;
  const [purpose, change] = useState("");
  const use = question?.uses.find((x) => x.decision.purpose === purpose.trim());
  const release = use?.edition?.id === entry.id;
  const [error, fail] = useState("");
  const [busy, setBusy] = useState(false);
  const [key, reset] = useState(operationId);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    if (!question || busy) return;
    setBusy(true);
    fail("");
    try {
      await request(base(research) + "/adopt", {
        method: "POST",
        body: JSON.stringify({
          operation_id: key,
          decision: {
            kind: "knowledge",
            question_id: question.id,
            expected_question_version: question.version,
            previous_id: use?.id ?? null,
            purpose: purpose.trim(),
            edition_id: release ? null : entry.id,
            change: data.get("change") ?? "criterion",
          },
          reason: data.get("reason"),
        }),
      });
      const scope = `“${question.question}”中的“${purpose.trim()}”`;
      complete(
        release
          ? `${scope}已撤回对本版的采用。`
          : `${scope}已采用第 ${entry.revision} 版。`,
      );
    } catch (reason) {
      fail((reason as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form
      className="knowledge-entry"
      onSubmit={submit}
      onChange={() => reset(operationId())}
    >
      <ReadFeedback label="研究问题" {...read} />
      {read.value && !questions.length && (
        <small>
          还没有命名研究问题。可以先试用这份资料，或请助手将它用于具体问题。
        </small>
      )}
      {questions.length > 0 && (
        <Uses questions={questions} entry={entry} select={select} />
      )}
      {questions.length > 0 && (
        <fieldset disabled={busy}>
          <label>
            研究问题
            <select
              aria-label="研究问题"
              value={question?.id ?? ""}
              required
              onChange={(e) => {
                setQuestion(e.target.value);
                change("");
              }}
            >
              {questions.length > 1 && (
                <option value="">选择要调整的问题</option>
              )}
              {questions.map((q) => (
                <option key={q.id} value={q.id}>
                  {q.question}
                </option>
              ))}
            </select>
          </label>
          {!!question?.uses.length && (
            <div className="knowledge-controls">
              <small>选择已有用途</small>
              {question.uses.map((u) => (
                <button
                  key={u.id}
                  type="button"
                  className="text-button"
                  aria-pressed={purpose === u.decision.purpose}
                  onClick={() => {
                    change(u.decision.purpose);
                    reset(operationId());
                  }}
                >
                  {u.decision.purpose}
                  {!u.edition && "（已撤回）"}
                </button>
              ))}
            </div>
          )}
          {question && (
            <>
              <label>
                用途
                <input
                  value={purpose}
                  required
                  placeholder="例如，界定亲属词的范围"
                  onChange={(e) => change(e.target.value)}
                />
              </label>
              {use?.edition?.target && (
                <small>
                  已采用{" "}
                  <button
                    className="text-button"
                    type="button"
                    onClick={() => select(use.edition!.target!)}
                  >
                    {use.edition.title}（第 {use.edition.revision} 版）
                  </button>
                </small>
              )}
              {use?.edition && !release && (
                <label>
                  这次调整
                  <select
                    key={use.id}
                    name="change"
                    defaultValue={
                      entry.table?.adjustments?.length
                        ? "exception"
                        : "criterion"
                    }
                  >
                    <option value="criterion">比较判据</option>
                    <option value="exception">局部例外</option>
                    <option value="correction">修订记录</option>
                    <option value="source">资料版本</option>
                    <option value="coverage">样本范围</option>
                    <option value="combined">几项同时改变</option>
                  </select>
                </label>
              )}
              <label>
                判断依据
                <textarea
                  name="reason"
                  required
                  rows={2}
                  key={JSON.stringify([question.id, use?.id])}
                />
              </label>
              <small>
                仅改变这个问题的这一用途。已有计算和报告保留原来的版本。
              </small>
              <button type="submit" disabled={!purpose.trim()}>
                {release
                  ? "撤回这项采用"
                  : use?.edition
                    ? "改用当前查看的版本"
                    : "为此用途采用这版"}
              </button>
            </>
          )}
        </fieldset>
      )}
      {error && <p role="alert">{error}</p>}
    </form>
  );
}

function checkedRows(text: string, limit: number) {
  const selected = new Set<number>();
  for (const part of text.split(/[\s,，、]+/).filter(Boolean)) {
    const parsed = /^(\d+)(?:[-–](\d+))?$/.exec(part);
    const lo = Number(parsed?.[1]),
      hi = Number(parsed?.[2] ?? lo);
    if (!parsed || lo < 1 || lo > hi || hi > limit)
      throw new Error("请填写表中显示的记录序号，例如 2、5 或 8-10。");
    for (let i = lo; i <= hi; i++) selected.add(i - 1);
  }
  return [...selected];
}

function Review({ entry, selection, research, complete }: Editor) {
  const [error, fail] = useState("");
  const [key, reset] = useState(operationId);
  const [busy, setBusy] = useState(false);
  const [positions, setPositions] = useState("");
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy) return;
    const data = new FormData(e.currentTarget);
    setBusy(true);
    fail("");
    try {
      const rows = checkedRows(
        String(data.get("rows") ?? ""),
        entry.table?.rows ?? 0,
      );
      const sources = data.getAll("sources").map(Number);
      if (!rows.length && !sources.length && !data.has("rule"))
        throw new Error("请选定要标记的内容。");
      await request(base(research) + "/review", {
        method: "POST",
        body: JSON.stringify({
          operation_id: key,
          entries: [
            {
              id: entry.id,
              accept_rule: data.has("rule"),
              source_indices: sources,
              row_indices: rows,
              undo: data.get("action") === "undo",
            },
          ],
        }),
      });
      complete(
        data.get("action") === "undo"
          ? "已撤销所选核读标记。"
          : "核读范围已保存。",
      );
    } catch (reason) {
      fail((reason as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form
      className="knowledge-entry"
      onSubmit={submit}
      onChange={() => reset(operationId())}
    >
      <fieldset disabled={busy}>
        {["criterion", "coding"].includes(entry.kind) && (
          <label>
            <input type="checkbox" name="rule" /> 认可比较判据
          </label>
        )}
        {entry.table && (
          <label>
            亲自核过的记录序号
            <input
              name="rows"
              value={positions}
              onChange={event => setPositions(event.target.value)}
              placeholder="例如 2、5 或 8-10"
            />
          </label>
        )}
        {!!entry.table && !!selection?.row_indices?.length && (
          <button type="button" className="text-button" onClick={() => {
            setPositions(selection.row_indices!.map(x => x + 1).join("、"));
            reset(operationId());
          }}>
            填入正在查看的 {selection.row_indices.length} 行
          </button>
        )}
        {entry.sources.map((s, i) => (
          <label key={i}>
            <input type="checkbox" name="sources" value={i} />{" "}
            {entry.review?.checked_sources?.includes(i) ? "已核　" : ""}
            {s.citation ?? s.label}
          </label>
        ))}
        <label>
          对勾选项和指定行
          <select name="action">
            <option value="check">确认核读</option>
            <option value="undo">撤销标记</option>
          </select>
        </label>
        <button type="submit">保存核读范围</button>
      </fieldset>
      {error && <p role="alert">{error}</p>}
    </form>
  );
}

export function Decisions(props: Props) {
  const [action, setAction] = useState<"review" | "adopt">();
  const [message, notify] = useState("");
  const complete = (text: string) => {
    setAction(undefined);
    notify(text);
    changed();
  };
  const { entry } = props;
  const review = entry.review;
  const rows = review?.checked_rows ?? [];
  const sources = review?.checked_sources ?? [];
  const rule = ["criterion", "coding"].includes(entry.kind);
  return (
    <>
      <div className="knowledge-controls">
        {rule && (
          <small>
            {review?.rule_accepted ? "研究者认可判据" : "尚未记录判据认可"}
          </small>
        )}
        {entry.table && (
          <small>
            已核读 {rows.length} / {entry.table.rows} 条
          </small>
        )}
        {entry.sources.length > 0 && (
          <small>
            已核对 {sources.length} / {entry.sources.length} 处来源
          </small>
        )}
      </div>
      {entry.collection === "study" && (
        <>
          <div className="knowledge-controls">
            {(rule || entry.sources.length > 0) && (
              <button
                className="text-button"
                type="button"
                aria-expanded={action === "review"}
                onClick={() =>
                  setAction(action === "review" ? undefined : "review")
                }
              >
                标记核读
              </button>
            )}
            {entry.retention === "locations" ? (
              <small>可直接引用出处。要用于判读，请先修订笔记。</small>
            ) : (
              <button
                className="text-button"
                type="button"
                aria-expanded={action === "adopt"}
                onClick={() =>
                  setAction(action === "adopt" ? undefined : "adopt")
                }
              >
                按问题采用
              </button>
            )}
          </div>
          {!action && message && <small role="status">{message}</small>}
          {action === "review" && <Review {...props} complete={complete} />}
          {action === "adopt" && <Adopt {...props} complete={complete} />}
        </>
      )}
    </>
  );
}
