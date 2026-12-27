import { createContext, useContext, useState } from "react";
import type { ResearchObjectReference } from "./api/workspace";
import type { components } from "./api/generated";
import { Modal } from "./Modal";

type Source = Extract<
  ResearchObjectReference,
  { kind: "exploration" | "code" }
>;
export type MemberSource = {
  source: Source;
  alongside?: Extract<Source, { kind: "code" }>;
  count?: number;
};

export const MemberLists = createContext<{
  keep: (source: MemberSource) => void;
  browse: (reference?: string) => void;
} | null>(null);

export function KeepMembers(props: MemberSource) {
  const lists = useContext(MemberLists);
  const { source, count } = props;
  if (!lists || count === 0) return null;
  if (
    source.kind === "exploration" &&
    (!source.object_keys?.length || !source.common_sample_ref)
  ) {
    return null;
  }
  return (
    <button
      type="button"
      className="text-button keep-members"
      title="保存这批原始记录，换一项测量继续观察"
      onClick={() => lists.keep(props)}
    >
      保存名单
    </button>
  );
}

export function BrowseMembers({ title = "样本名单" }: { title?: string }) {
  const lists = useContext(MemberLists);
  if (!lists) return null;
  return (
    <button
      type="button"
      className="text-button"
      onClick={() => lists.browse()}
    >
      {title}
    </button>
  );
}

const reasons = {
  different_source: "来自其他资料库，没有相同的原始条目",
  outside_scope: "条目不在当前材料范围内",
  changed_pair: "两端仍在，原配对已改变",
  ambiguous: "有多条可能的对应，尚不能确定",
};

export function MemberListScope({
  reading,
  usable,
  candidates,
  showTotals = true,
}: {
  reading: components["schemas"]["MemberListReading"];
  usable: number;
  candidates: number;
  showTotals?: boolean;
}) {
  const lists = useContext(MemberLists);
  const [checking, inspect] = useState(false);
  return (
    <div className="member-list-scope" role="group" aria-label="固定名单范围">
      {lists ? (
        <button
          type="button"
          title={reading.title}
          onClick={() => lists.browse(reading.ref)}
        >
          {reading.title}
        </button>
      ) : (
        <strong>{reading.title}</strong>
      )}
      <span>原名单 {reading.count} 条</span>
      {reading.unmatched.length > 0 && (
        <button type="button" onClick={() => inspect(true)}>
          未对应 {reading.unmatched.length} 条
        </button>
      )}
      {reading.matched !== candidates && (
        <span>
          {reading.matched} 条对应 {candidates} 个不同对象
        </span>
      )}
      {showTotals && (
        <span>
          本次可用 <strong>{usable}</strong> 条
        </span>
      )}
      {showTotals && candidates > usable && (
        <span>未纳入 {candidates - usable} 条</span>
      )}
      {checking && (
        <Modal title="原名单中未对应的记录" close={() => inspect(false)}>
          <p>以下记录保留在原名单中，未进入当前材料的统计范围。</p>
          <ol>
            {reading.unmatched.map((item) => (
              <li key={JSON.stringify([item.language_keys, item.society_key])}>
                {item.label}　{reasons[item.reason]}
                <small>
                  　
                  {[...item.language_keys, item.society_key]
                    .filter(Boolean)
                    .join(" → ")}
                </small>
              </li>
            ))}
          </ol>
        </Modal>
      )}
    </div>
  );
}
