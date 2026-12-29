import type { ResearchObjectReference } from "../../shared/api/workspace";
import type { DomainView } from "../../shared/api/visualizations";

type ViewReference = Extract<ResearchObjectReference, {kind: "exploration" | "visualization"}>;

export const domainViews: Record<DomainView, string> = {
  linked: "地图与谱系",
  map: "地图",
  phylogeny: "谱系",
  missing: "缺失",
  sample: "共同样本",
};
export const explorationViews = {
  ...domainViews,
  distribution: "分布",
  table: "原观察表",
};

/** Describe the view separately from the membership shared across views. */
export function viewLabel(
  ref: ViewReference,
  { caption, title }: { caption?: string; title?: string } = {},
) {
  const view = ref.kind === "exploration" ? ref.reading?.view : ref.reading;
  const mode = ref.selection_mode === "selected" ? "只看选区"
    : ref.selection_mode === "compare" ? "与其余比较" : "";
  const n = ref.object_keys?.length;
  const subject = caption || ref.selection_label || (n ? `所选原对象 ${n} 个` : "");
  return [...new Set([view && explorationViews[view], mode, subject, title].filter(Boolean))].join("，")
    || (ref.kind === "exploration" ? "探索变量与范围" : "领域视图");
}
