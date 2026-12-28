import { useState } from "react";
import { request } from "../../shared/api/client";
import { sourceNumber } from "../../shared/materials";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import { base, type Edition } from "./editions";

type Fields = Record<string, unknown>;
type Changes = Record<string, { saved: unknown; current: unknown }>;
type Comparison = {
  status:
    | "changed"
    | "same_version"
    | "same_content"
    | "unresolved"
    | "not_frozen"
    | "unavailable";
  saved_version?: string;
  current_version?: string;
  source_address?: { field?: string; text_range?: number[] };
  selected_field_changed?: boolean;
  saved_record?: Fields;
  current_record?: Fields;
  saved_meaning?: { category?: { name?: string } | null };
  current_meaning?: { category?: { name?: string } | null };
  differences?: {
    record?: Changes;
    variable?: Changes;
    codes?: Changes;
    domain?: Changes;
    text?: unknown;
  };
};

const names: Record<string, string> = {
  value_raw: "原值",
  code_id: "类别代码",
  comment: "注释",
  description: "说明",
  name: "名称",
  language_id: "语言",
  society_id: "社会",
  variable_id: "变量",
  observation_id: "观测编号",
  source: "出处",
  source_id: "出处编号",
  datatype: "取值类型",
  missing_markers: "缺失标记",
};

function fieldName(key: string) {
  return Object.hasOwn(names, key) ? names[key] : key;
}

export function valueText(value: unknown): string {
  if (value == null) return "空值";
  if (Array.isArray(value)) return value.map(valueText).join("、");
  if (typeof value === "object") {
    return Object.entries(value)
      .filter(([, v]) => v != null)
      .map(
        ([name, v]) =>
          (name === "name" ? "" : fieldName(name) + "　") + valueText(v),
      )
      .join("\n");
  }
  return value === "" ? "空字符串" : String(value);
}

export function RecordFields({ row }: { row: Fields }) {
  return (
    <dl className="knowledge-record">
      {Object.entries(row).map(([name, value]) => (
        <div key={name}>
          <dt title={name}>{fieldName(name)}</dt>
          <dd>{valueText(value)}</dd>
        </div>
      ))}
    </dl>
  );
}

function OriginalRecord({ url }: { url: string }) {
  const result = useObjectRead(url, (signal) =>
    request<{ value: Fields }>(url, { signal }),
  );
  return (
    <>
      <ReadFeedback {...result} label="公共原表" />
      {result.value && <RecordFields row={result.value.value} />}
    </>
  );
}

function summary(data: Comparison) {
  const { status, differences: d, source_address: address } = data;
  switch (status) {
    case "same_version":
      return "资料版本相同，这处内容一致。";
    case "same_content":
      return "资料版本已更新，这处内容一致。";
    case "not_frozen":
      return "未保留足够的原始资料，无法据此核对或复算原结果。";
    case "unresolved":
      return "在当前资料库中无法确认这处来源或其定义。";
    case "unavailable":
      return "当前资料库暂时无法读取，请稍后再核对。";
    case "changed": {
      if (d?.text)
        return address?.text_range
          ? "选段所在的原文已有改动，请核对这段引文是否受影响。"
          : "这处原文已有改动，请重新核对引文。";
      const field = address?.field;
      const changed = data.selected_field_changed;
      const selected =
        field && changed !== undefined
          ? fieldName(field) + (changed ? "有变化。" : "未变。")
          : "";
      if (d?.domain?.missing_markers)
        return selected + "缺失标记有变，请核对哪些记录应计入。";
      if (d?.domain?.datatype)
        return selected + "取值类型有变，请核对读法和计算。";
      if (d?.codes && !d.record && !d.variable)
        return selected + "分类已调整，请核对各类的含义。";
      if (d?.variable || d?.codes)
        return selected + "变量说明或分类有变，请核对原码的含义。";
      if (selected && changed) return selected;
      const keys = Object.keys(d?.record ?? {});
      if (selected)
        return (
          selected +
          (keys.length === 1
            ? fieldName(keys[0]) + "有变化。"
            : "其他字段有变化。")
        );
      return "这条记录有变化。";
    }
  }
}

function recordValue(name: string, value: unknown, meaning?: string) {
  return name === "code_id" && meaning
    ? valueText(value) + "　" + meaning
    : valueText(value);
}

function ComparisonResult({ data }: { data: Comparison }) {
  const { differences: d } = data;
  const selected = data.source_address?.field;
  const records = Object.entries(d?.record ?? {});
  if (selected)
    records.sort(([a], [b]) => Number(b === selected) - Number(a === selected));
  const rows = [
    ...records.map(([name, pair]) => ({
      field: fieldName(name),
      saved: recordValue(name, pair.saved, data.saved_meaning?.category?.name),
      current:
        data.current_record && !Object.hasOwn(data.current_record, name)
          ? "不再列出此字段"
          : recordValue(
              name,
              pair.current,
              data.current_meaning?.category?.name,
            ),
    })),
    ...Object.entries(d?.domain ?? {}).map(([name, pair]) => ({
      field: fieldName(name),
      saved: valueText(pair.saved) || "无",
      current: valueText(pair.current) || "无",
    })),
    ...Object.entries(d?.variable ?? {}).map(([name, pair]) => ({
      field: "变量" + fieldName(name),
      saved: valueText(pair.saved),
      current: valueText(pair.current),
    })),
    ...Object.entries(d?.codes ?? {}).map(([code, pair]) => ({
      field: "类别 " + code,
      saved: pair.saved == null ? "原无此类" : valueText(pair.saved),
      current: pair.current == null ? "不再列出" : valueText(pair.current),
    })),
  ];
  const [all, setAll] = useState(false);
  return (
    <div className="knowledge-source-check">
      <p role="status">{summary(data)}</p>
      {rows.length > 0 && (
        <table aria-label="来源有变化的部分">
          <thead>
            <tr>
              <th>核对项</th>
              <th>记录时</th>
              <th>当前库</th>
            </tr>
          </thead>
          <tbody>
            {(all ? rows : rows.slice(0, 4)).map(
              ({ field, saved, current }) => (
                <tr key={field}>
                  <th scope="row">{field}</th>
                  <td>{saved}</td>
                  <td>{current}</td>
                </tr>
              ),
            )}
          </tbody>
        </table>
      )}
      {rows.length > 4 && (
        <button
          type="button"
          className="text-button"
          aria-expanded={all}
          onClick={() => setAll(!all)}
        >
          {all ? "仅看前 4 项" : "查看其余 " + (rows.length - 4) + " 项"}
        </button>
      )}
      {(data.saved_version || data.saved_record) && (
        <details>
          <summary>
            {data.saved_record ? "版本与原记录" : "查看来源版本"}
          </summary>
          {data.saved_version && <small>记录时　{data.saved_version}</small>}
          {data.current_version && (
            <small>当前库　{data.current_version}</small>
          )}
          {data.saved_record && <RecordFields row={data.saved_record} />}
        </details>
      )}
    </div>
  );
}

function CompareSource({ url }: { url: string }) {
  const result = useObjectRead(url, (signal) =>
    request<Comparison>(url, { signal }),
  );
  return (
    <>
      <ReadFeedback {...result} label="来源对照" />
      {result.value && <ComparisonResult data={result.value} />}
    </>
  );
}

export function PublicEvidence({
  research,
  id,
  index,
  address,
}: {
  research: string;
  id: string;
  index: number;
  address: Edition["sources"][number]["address"];
}) {
  const [view, setView] = useState<"record" | "compare" | null>(null);
  const row = address.type === "public" && !address.path;
  const variable =
    address.type === "measurement" &&
    typeof address.measurement === "string" &&
    sourceNumber(address.measurement);
  if (!row && !variable && address.type !== "document") return null;
  const url =
    base(research) + "/editions/" + encodeURIComponent(id) + "/public/" + index;
  return (
    <>
      <div className="knowledge-controls knowledge-check-actions">
        {row && (
          <button
            type="button"
            className="text-button"
            aria-expanded={view === "record"}
            onClick={() => setView(view === "record" ? null : "record")}
          >
            {view === "record" ? "收起原表" : "核对公共原表"}
          </button>
        )}
        <button
          type="button"
          className="text-button"
          aria-expanded={view === "compare"}
          onClick={() => setView(view === "compare" ? null : "compare")}
        >
          {view === "compare" ? "收起对照" : "与当前库对照"}
        </button>
      </div>
      {view === "record" && <OriginalRecord url={url} />}
      {view === "compare" && <CompareSource url={url + "?compare=true"} />}
    </>
  );
}
