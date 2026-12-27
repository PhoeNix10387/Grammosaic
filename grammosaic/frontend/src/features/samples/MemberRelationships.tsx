import { useState } from "react";
import { request } from "../../shared/api/client";
import { formatNumber } from "../../shared/formatNumber";
import { Modal } from "../../shared/Modal";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import type { Sample } from "./CommonSampleFormation";

type Member = NonNullable<Sample["members"]>[number];
type Endpoint = { object_key: string; column_id?: string };
export type MemberSelection = { sampleRef: string; endpoints: Endpoint[] };

export function MemberName({
  sample,
  row,
  side,
  inspect,
}: {
  sample: Sample;
  row: Member;
  side: "language" | "society";
  inspect: (selection: MemberSelection) => void;
}) {
  const name = String(row[side + "_name"] || row[side + "_key"]);
  const endpoints = new Map<string, Endpoint>();
  if (side === "society") {
    const key = row.society_key;
    if (typeof key === "string" && key.startsWith("dplace:"))
      endpoints.set(key, { object_key: key });
  } else {
    // A cross-source language key can be a Glottocode. Select an original column.
    for (const [column, key] of Object.entries(row.object_keys ?? {})) {
      if (
        sample.columns[column]?.unit === "original_language_record" &&
        typeof key === "string" &&
        /^(wals|grambank|autotyp):/.test(key) &&
        !endpoints.has(key)
      )
        endpoints.set(key, { object_key: key, column_id: column });
    }
  }
  if (!endpoints.size) return name;
  return (
    <button
      type="button"
      className="text-button sample-member-name"
      aria-label={name + "，查看地区与谱系"}
      title="查看地区与谱系"
      aria-haspopup="dialog"
      onClick={() =>
        inspect({
          sampleRef: sample.sample_ref,
          endpoints: [...endpoints.values()],
        })
      }
    >
      {name}
    </button>
  );
}

type Detail = {
  object_id: string;
  name: string | null;
  glottocode: string | null;
  geography: {
    coordinate_status: string;
    latitude: string | null;
    longitude: string | null;
    area: string | null;
    assignment_method: string;
    reference_id: string | null;
  };
  language_reference: { inherited_from: string | null };
  evidence: {
    tied_reference_points: {
      reference_id: string;
      name: string;
      area: string;
      distance_km: number;
    }[];
    lineage: { glottocode: string; name: string }[];
    edge_matches: { node_id: string }[];
    reference: {
      reference_id: string;
      kind: string;
      parent_id: string | null;
      branch_length: string | null;
    } | null;
  };
};

const kinds: Record<string, string> = {
  exact_leaf: "EDGE 原树叶",
  grafted_leaf: "补枝树叶",
  group: "分组参照，无树枝",
  independent: "独立参照，无树枝",
};

function Facts({ value }: { value: Detail }) {
  const {
    geography: geo,
    evidence: facts,
    language_reference: binding,
  } = value;
  const ref = facts.reference;
  const donors = facts.tied_reference_points;
  const society = value.object_id.startsWith("dplace:");
  return (
    <>
      <p>
        <strong>{value.name}</strong>　<code>{value.object_id}</code>
      </p>
      <h3>{society ? "社会原记录的位置" : "语言原记录的位置"}</h3>
      <p>
        {geo.area ?? "未分配地区"}
        {geo.assignment_method === "source_area" && "（AUTOTYP 原标签）"}
        {geo.assignment_method === "nearest_reference_point" &&
          "（按最近参照点补充）"}
        {"，"}
        {geo.coordinate_status === "valid"
          ? `纬度 ${geo.latitude}°，经度 ${geo.longitude}°`
          : geo.coordinate_status === "missing"
            ? "坐标缺失"
            : "坐标无效"}
      </p>
      {donors.length > 0 && (
        <>
          <strong>
            {donors.length > 1 ? `${donors.length} 个等距参照点` : "最近参照点"}
          </strong>
          <ul>
            {donors.map((point) => (
              <li key={point.reference_id}>
                {point.reference_id === geo.reference_id && (
                  <strong>已选　</strong>
                )}
                {point.name}（{point.reference_id}），{point.area}，相距{" "}
                {formatNumber(point.distance_km)} 公里
              </li>
            ))}
          </ul>
        </>
      )}
      <h3>{society ? "该社会所关联语言的 Glottolog 分类路径" : "Glottolog 分类路径"}</h3>
      <p>
        {facts.lineage.length
          ? facts.lineage
              .map((node) => `${node.name}（${node.glottocode}）`)
              .join(" › ")
          : value.glottocode
            ? `未找到 ${value.glottocode} 的分类路径`
            : "未登记 Glottocode"}
      </p>
      <h3>{society ? "关联语言的谱系参照" : "谱系参照"}</h3>
      <p>
        {facts.edge_matches.length
          ? "直接匹配 EDGE 原树叶 " +
            facts.edge_matches.map((item) => item.node_id).join("、")
          : "无直接匹配的 EDGE 原树叶"}
      </p>
      {ref ? (
        <p>
          {binding.inherited_from && `继承自 ${binding.inherited_from}，`}
          {kinds[ref.kind] ?? ref.kind}　<code>{ref.reference_id}</code>
          {ref.parent_id && `，父节点 ${ref.parent_id}`}
          {ref.branch_length != null && `，枝长 ${ref.branch_length}`}
        </p>
      ) : (
        <p>无可用的分析参照</p>
      )}
    </>
  );
}

export function MemberRelationships({
  research,
  selection,
  close,
}: {
  research: string;
  selection: MemberSelection;
  close: () => void;
}) {
  const [index, select] = useState(0);
  const endpoint = selection.endpoints[index];
  const body = JSON.stringify({
    sample_ref: selection.sampleRef,
    view: "relationships",
    ...endpoint,
  });
  const read = useObjectRead(research + body, async (signal) => {
    const result = await request<{ relationships: { object: Detail } }>(
      `/researches/${research}/samples/read`,
      { method: "POST", body, signal, readOnly: true },
    );
    const value = result.relationships?.object;
    if (value?.object_id !== endpoint.object_key || !value.evidence)
      throw new Error("未能核对该成员的来源记录。");
    return value;
  });
  return (
    <Modal
      title="地区与谱系"
      close={close}
      layout="reading"
      className="research-detail-window"
    >
      <section className="sample-member-relationships">
        {selection.endpoints.length > 1 && (
          <label>
            语言来源记录　
            <select
              value={index}
              onChange={(event) => select(Number(event.target.value))}
            >
              {selection.endpoints.map((item, i) => (
                <option key={item.object_key} value={i}>
                  {item.object_key}
                </option>
              ))}
            </select>
          </label>
        )}
        <ReadFeedback label="地区与谱系" {...read} />
        {read.value && <Facts value={read.value} />}
      </section>
    </Modal>
  );
}
