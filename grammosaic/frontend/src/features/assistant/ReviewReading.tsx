import { useState } from "react";
import { request } from "../../shared/api/client";
import type { components } from "../../shared/api/generated";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import { useCopyMessage } from "./AssistantMessageActions";
import type { Task } from "./taskState";
import "./review-reading.css";

const headings = {
  support: "支持依据", counterexamples: "反例", undetermined: "尚不能判断", limitations: "局限",
};
type Source = {
  id: string; tool: string; project_id?: string; truncated: boolean;
  shown_characters: number; total_characters: number; same_original_bytes_as?: string;
  scope: {
    kind: string; row_indices?: number[]; row_count?: number; page?: number;
    line_start?: number; line_end?: number; character_start?: number; visual_gap?: boolean;
  };
};
type Review = {
  question: string;
  sources: Source[];
  assessment: { kind: "assessment" } & Record<keyof typeof headings, { text: string; sources: string[] }[]>;
  calculation?: {
    language: "python" | "r"; status: string; returncode: number | null;
    script: string; stdout: string; stderr: string; stdout_truncated: boolean; stderr_truncated: boolean;
  } | null;
};

export function reviewCalculation(status: unknown) {
  if (status === "succeeded") return "单独复算已完成";
  if (status === "timed_out") return "单独复算超时";
  if (status === "failed") return "单独复算失败";
  if (status === "cancelled") return "单独复算已取消";
}

const scopes: Record<string, string> = {
  whole_file: "整份文件", selected_rows: "所选数据行", script_lines: "脚本片段",
  json_selection: "所选 JSON 片段", project_text: "文本片段", uploaded_text: "文本片段",
  uploaded_passage: "所选段落", search_snippet: "检索摘录", abstract_only: "仅摘要",
  selected_search_passage: "检索段落", located_quotation: "引文", page_read: "网页正文片段",
  undetermined_source_text: "获取方式不详的片段",
};

function sourceScope(source: Source, numbers: Map<string, number>) {
  const { scope, tool } = source;
  const category = tool === "code.read" ? "分析程序" : tool === "code.artifact" ? "计算产物"
    : tool === "research.files" ? source.project_id ? "项目文件" : "上传文件"
    : tool === "variables.source" ? "变量出处" : tool === "web.fetch" ? "网页" : "文献";
  const parts = [category, scopes[scope.kind] ?? "所选原文"];
  const rows = scope.row_indices;
  if (rows?.length && rows.length <= 6) parts.push(`第 ${rows.map(i => i + 1).join("、")} 条数据`);
  else if (rows?.length || scope.row_count) parts.push(`共 ${rows?.length || scope.row_count} 行`);
  if (scope.page != null) parts.push(`第 ${scope.page} 页`);
  if (scope.line_start != null) parts.push(`第 ${scope.line_start}${
    scope.line_end && scope.line_end !== scope.line_start ? "–" + scope.line_end : ""} 行`);
  if (scope.character_start != null) parts.push(`从第 ${scope.character_start + 1} 个字符起`);
  if (scope.visual_gap) parts.push("图像内容可能缺失");
  if (source.truncated) parts.push(`阅读文本已截断，展示 ${source.shown_characters} / ${source.total_characters} 字符`);
  const same = source.same_original_bytes_as && numbers.get(source.same_original_bytes_as);
  if (same) parts.push(`与材料 ${same} 的原件内容相同`);
  return parts.join("，");
}

function opinion(result: components["schemas"]["ToolResult"], task: Task, reference: string) {
  const value = result.data?.value as Review | undefined;
  if (result.research_id !== task.research_id || result.tool !== "research.review" ||
      result.status !== "ok" || result.result_ref !== reference ||
      value?.assessment?.kind !== "assessment" || !value.sources?.length)
    throw new Error("无法确认这次复核的记录。");
  const numbers = new Map(value.sources.map((item, i) => [item.id, i + 1]));
  const sections = [["争点", value.question]];
  const { argument, conditions } = result.input ?? {};
  if (typeof argument === "string" && argument) sections.push(["待检验的论证", argument]);
  if (typeof conditions === "string" && conditions) sections.push(["共同条件", conditions]);
  for (const key of Object.keys(headings) as (keyof typeof headings)[]) {
    const lines = value.assessment[key].map(({ text, sources }) =>
      `${text}（材料 ${sources.map(id => numbers.get(id) ?? "未定位").join("、")}）`);
    if (lines.length) sections.push([headings[key], lines.join("\n")]);
  }
  sections.push(["复核材料", value.sources.map((source, i) =>
    `材料 ${i + 1}　${sourceScope(source, numbers)}`).join("\n")]);
  return { sections, calculation: value.calculation };
}

function Copy({ label, text }: { label: string; text: string }) {
  const { copied, copy } = useCopyMessage(text);
  return <button type="button" className="text-button" onClick={e => void copy(e.currentTarget)}>
    {copied == null ? `复制${label}` : copied ? "已复制" : "复制失败，请手动选择"}
  </button>;
}

function Output({ label, text, truncated }: { label: string; text: string; truncated?: boolean }) {
  return <div>
    <strong>{label}</strong> {text && <Copy label={label} text={text} />}
    {truncated && <span>已截断，仅保留部分内容</span>}
    {text ? <pre>{text}</pre> : <span>无输出</span>}
  </div>;
}

const note = "复核意见只针对所列材料，不增加独立观测，也不代表已采纳。";

export function ReviewReading({ task, reference }: { task: Task; reference: string }) {
  const [open, setOpen] = useState(false);
  const path = `/researches/${encodeURIComponent(task.research_id)}/tasks/${encodeURIComponent(task.id)}` +
    `/artifacts/${encodeURIComponent(reference)}`;
  const read = useObjectRead(path, async signal => {
    const result = await request<components["schemas"]["ToolResult"]>(path, { signal });
    return opinion(result, task, reference);
  }, undefined, { enabled: open, reuseCompleted: true });
  const { sections, calculation } = read.value ?? {};
  return <div className="assistant-review-reading">
    <button type="button" className="text-button" aria-expanded={open} onClick={() => setOpen(!open)}>
      {open ? "收起复核详情" : "查看复核意见和复算"}
    </button>
    {open && (!sections
      ? <ReadFeedback label="复核详情" {...read} error={read.error && "未能取得对应的复核记录。"} />
      : <>
        {sections.map(([heading, body]) => <p key={heading}><strong>{heading}</strong>　{body}</p>)}
        <p>{note} <Copy label="复核意见"
          text={[...sections.map(parts => parts.join("\n")), note].join("\n\n")} /></p>
        {calculation && <>
          <p><strong>{reviewCalculation(calculation.status) ?? "单独复算状态不详"}</strong>
            {calculation.language === "r" ? "（R）" : "（Python）"}
            {calculation.status !== "succeeded" && calculation.returncode != null && `，退出码 ${calculation.returncode}`}</p>
          <Output label="复算程序" text={calculation.script} />
          <Output label="标准输出" text={calculation.stdout} truncated={calculation.stdout_truncated} />
          {(calculation.stderr || calculation.stderr_truncated) &&
            <Output label="错误输出" text={calculation.stderr} truncated={calculation.stderr_truncated} />}
        </>}
      </>)}
  </div>;
}
