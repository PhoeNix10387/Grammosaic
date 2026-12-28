import { useState } from "react";
import { request } from "../../shared/api/client";
import { base, changed, type S } from "../knowledge/editions";
import type { Task } from "./taskState";
import "./knowledge-confirmations.css";

type Props = { task: Task; refresh: () => Promise<unknown> };

const wording = {
  retain: {
    action: "存入个人笔记",
    effect: "其他研究也能查到，删除本研究后仍会保留。",
    button: "确认留存",
    done: "已确认存入个人笔记",
  },
  copy: {
    action: "另存到本研究",
    effect: "撤回个人笔记后，这份独立副本仍会保留。",
    button: "确认另存",
    done: "已确认另存到本研究",
  },
  review: {
    action: "本人的核读记录",
    effect: "请核对是否符合你亲自查阅或认可的范围。",
    button: "确认核读范围",
    done: "已确认核读范围",
  },
};

function Decision({ task, item, refresh }: Props & { item: S["KnowledgeConfirmation"] }) {
  const [busy, submitting] = useState(false);
  const [error, fail] = useState("");
  const [received, acknowledge] = useState(false);
  const text = wording[item.action];
  const scope = item.items.map(({ edition_id, title, revision, scope }, i) => (
    <div className="knowledge-confirmation-item" key={edition_id + "/" + i}>
      <strong>{title}</strong> <small>第 {revision} 版</small>
      {scope.map((description, index) => <p key={index}>{description}</p>)}
    </div>
  ));
  if (received || item.confirmed) {
    return (
      <details className="knowledge-confirmation-completed">
        <summary>
          <span role="status">{text.done}</span>
          {item.items.length > 1 && `（${item.items.length} 项）`}
        </summary>
        {scope}
      </details>
    );
  }
  if (task.status !== "succeeded" && task.status !== "waiting_for_input") return null;
  async function confirm() {
    if (busy) return;
    submitting(true);
    fail("");
    try {
      const response = await request<{ confirmed: boolean }>(base(task.research_id) + "/confirm", {
        method: "POST",
        body: JSON.stringify({ task_id: task.id, generation: task.generation, id: item.id }),
      });
      if (!response.confirmed) throw new Error("未收到确认结果，请核对后重试。");
    } catch (reason) {
      fail((reason as Error).message);
      submitting(false);
      return;
    }
    // A failed refresh cannot undo an acknowledged write.
    acknowledge(true);
    changed();
    void refresh().catch(() => {});
  }
  return (
    <section className="knowledge-confirmation" aria-label={text.action}>
      <strong>{text.action}</strong>
      <p>{text.effect}</p>
      {scope}
      <button type="button" onClick={confirm} disabled={busy}>
        {busy ? "正在确认…" : text.button}
      </button>
      {error && <p role="alert">{error}</p>}
    </section>
  );
}

export function KnowledgeConfirmations({ task, refresh }: Props) {
  return task.result?.knowledge_confirmations?.map((item) => (
    <Decision key={JSON.stringify([task.research_id, task.id, task.generation, item.id])}
      task={task} item={item} refresh={refresh} />
  ));
}
