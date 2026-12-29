import { useMemo } from "react";
import { hierarchy, pack, type HierarchyCircularNode } from "d3-hierarchy";
import { availabilityColors, plotColors } from "../../shared/scientificVisuals";
import type {
  ClassificationCoverage,
  ClassificationForestModel,
  ClassificationSelectionOperation,
} from "./ClassificationForest";

export type ClassificationColorSegment = {
  color: string;
  label: string;
  weight?: number;
};

type CrownMark =
  | { kind: "layout"; children: CrownMark[] }
  | { kind: "group"; id: string; children: CrownMark[] }
  | { kind: "language"; id: string };

export const classificationCoverageStyles = {
  usable: { label: "可用", color: availabilityColors.usable },
  unavailable: { label: "不可用", color: availabilityColors.unavailable },
  unresolved: { label: "未确定", color: availabilityColors.unresolved },
  excluded_by_selection: { label: "未纳入", color: plotColors.axis },
  absent: { label: "无此资料", color: plotColors.grid },
};

function projectCrowns(
  model: ClassificationForestModel,
  roots: string[],
  focus: string | null,
): CrownMark {
  const populatedChildren = (id: string) =>
    (model.children.get(id) ?? []).filter(
      (child) => model.descendants.get(child)!.length > 0,
    );
  const language = (id: string): CrownMark => ({ kind: "language", id });
  const group = (id: string, remainingLevels: number): CrownMark => {
    // Keep this displayed node's identity and bypass unary paths below it.
    // A direct language association makes a node a genuine fork in the view.
    let branch = id;
    let children = populatedChildren(branch);
    while (children.length === 1 && !model.associated.has(branch)) {
      branch = children[0];
      children = populatedChildren(branch);
    }
    return {
      kind: "group",
      id,
      children:
        remainingLevels > 0
          ? [
              ...(model.associated.get(branch) ?? []).map((item) =>
                language(item.language_id),
              ),
              ...children.flatMap((child) => {
                const ids = model.descendants.get(child)!;
                return ids.length === 1
                  ? ids.map(language)
                  : [group(child, remainingLevels - 1)];
              }),
            ]
          : model.descendants.get(id)!.map(language),
    };
  };
  return focus
    ? group(focus, 2)
    : {
        kind: "layout",
        children: roots
          .filter((id) => model.descendants.get(id)!.length > 0)
          .map((id) => group(id, 1)),
      };
}

// Arrange small, similarly sized crowns on aligned rows. One shared scale
// preserves every language's area, including languages in singleton crowns.
function alignCrowns(root: HierarchyCircularNode<CrownMark>, width: number, height: number, model: ClassificationForestModel) {
  const roots = root.children ?? [];
  if (roots.length < 2 || roots.length > 28 || roots.some((r) => r.value! > 8)) return;
  const w = width - 20;
  const h = height - 68;
  let columns = 0;
  let score = 0;
  for (let count = 1; count <= roots.length && w / count >= 92; count++) {
    const row = h / Math.ceil(roots.length / count);
    const fit = Math.min(w / count, row * 1.52);
    if (row >= 54 && fit > score) {
      columns = count;
      score = fit;
    }
  }
  if (!columns) return;
  const cellWidth = w / columns;
  const cellHeight = h / Math.ceil(roots.length / columns);
  const font = cellWidth >= 125 ? 12 : 11;
  const limit = Math.floor((cellWidth - 8) / (font * 0.55));
  const wrap = roots.some(({ data }) =>
    data.kind === "group" && (model.nodes.get(data.id)!.name ?? model.nodes.get(data.id)!.glottocode).length > limit,
  );
  const label = wrap ? 32 : 20;
  const radius = Math.min(45, (cellHeight - label - 4) / 2, cellWidth / 3);
  const scale = radius / Math.max(...roots.map((r) => r.r));
  roots.forEach((group, index) => {
    const { x, y } = group;
    const column = index % columns;
    const row = Math.floor(index / columns);
    const count = Math.min(columns, roots.length - row * columns);
    const cx = w / 2 + (column - (count - 1) / 2) * cellWidth;
    const cy = 30 + (row + 0.5) * cellHeight - label / 2;
    for (const node of group.descendants()) {
      node.x = cx + (node.x - x) * scale;
      node.y = cy + (node.y - y) * scale;
      node.r *= scale;
    }
  });
  return { limit, radius, font };
}

function crownLines(name: string, limit: number) {
  if (name.length <= limit) return [name];
  const mid = Math.ceil(name.length / 2);
  const breaks = Array.from(name.matchAll(/[ -]/g), (match) => match.index + 1)
    .filter((n) => n <= limit && name.length - n <= limit);
  const split = breaks.sort((a, b) => Math.abs(a - mid) - Math.abs(b - mid))[0] ?? Math.min(mid, limit);
  const rest = name.slice(split);
  return [name.slice(0, split).trim(), rest.length > limit ? rest.slice(0, limit - 1) + "…" : rest];
}

function sectors(segments: readonly ClassificationColorSegment[], r: number) {
  if (segments.length === 1) return <circle r={r} fill={segments[0].color} />;
  const total = segments.reduce(
    (sum, segment) => sum + (segment.weight ?? 1),
    0,
  );
  let start = -Math.PI / 2;
  return segments.map((segment, index) => {
    const angle = ((segment.weight ?? 1) / total) * 2 * Math.PI;
    const end = start + angle;
    const point = (a: number) => `${r * Math.cos(a)},${r * Math.sin(a)}`;
    const d = `M0,0 L${point(start)} A${r},${r} 0 ${angle > Math.PI ? 1 : 0} 1 ${point(end)} Z`;
    start = end;
    return <path key={index} d={d} fill={segment.color} />;
  });
}

export function ClassificationCrowns({
  model,
  sampleOverview,
  roots,
  focus,
  size,
  highlighted,
  activeLanguageId,
  coverage,
  languageColorSegments,
  onFocus,
  onSelect,
  onChoose,
  onInspectLanguage,
}: {
  model: ClassificationForestModel;
  sampleOverview?: boolean;
  roots: string[];
  focus: string | null;
  size: { width: number; height: number };
  highlighted: ReadonlySet<string>;
  activeLanguageId?: string;
  coverage?: ClassificationCoverage;
  languageColorSegments?: ReadonlyMap<
    string,
    readonly ClassificationColorSegment[]
  >;
  onFocus: (id: string) => void;
  onSelect: (
    id: string,
    ids: string[],
    operation: ClassificationSelectionOperation,
  ) => void;
  onChoose: (
    id: string,
    trigger: SVGElement,
    operation: ClassificationSelectionOperation,
  ) => void;
  onInspectLanguage?: (id: string) => void;
}) {
  const { width, height } = size;
  const { marks, grid } = useMemo(() => {
    const root = hierarchy(projectCrowns(model, roots, focus), (mark) =>
      mark.kind === "language" ? undefined : mark.children,
    )
      .sum((mark) => (mark.kind === "language" ? 1 : 0))
      .sort((a, b) => b.value! - a.value!);
    if (!root.value) return { marks: [] };
    const packed = pack<CrownMark>()
      .size([Math.max(1, width - 20), Math.max(1, height - (sampleOverview ? 86 : 20))])
      .padding((node) => (node.depth === 0 ? 7 : node.depth === 1 ? 3 : 1))(
        root,
      );
    const grid = sampleOverview && !focus ? alignCrowns(packed, width, height, model) : undefined;
    return { marks: packed.descendants(), grid };
  }, [model, roots, focus, width, height, sampleOverview]);
  const operation = (event: {
    shiftKey: boolean;
    ctrlKey: boolean;
    metaKey: boolean;
  }) =>
    event.shiftKey || event.ctrlKey || event.metaKey ? "toggle" : "replace";
  const groups = marks.flatMap(({ data, depth, r, x, y }) => {
    if (data.kind !== "group") return [];
    const ids = model.descendants.get(data.id)!;
    const node = model.nodes.get(data.id)!;
    const name = node.name ?? node.glottocode;
    const selected = ids.filter((id) => highlighted.has(id)).length;
    return [{ data, id: data.id, ids, name, node, selected, depth, r, x, y }];
  });
  const allVisibleSelected =
    marks.length > 0 &&
    marks.every(
      ({ data }) => data.kind !== "language" || highlighted.has(data.id),
    );
  // D3 lists parents before descendants. A complete crown can carry the outline for its whole selection.
  const fullCrowns = new Set(groups.filter(group => group.selected > 1 && group.selected === group.ids.length).map(group => group.data));
  const insideFullCrown = new Set<CrownMark>();
  for (const { data, parent } of marks) {
    if (parent && (insideFullCrown.has(parent.data) ||
        (parent.data.kind === "group" && fullCrowns.has(parent.data)))) insideFullCrown.add(data);
  }
  const muted = new Set<CrownMark>();
  if (!focus && groups.some(({ selected }) => selected > 0)) {
    const unselectedFamilies = new Set(
      groups
        .filter(({ depth, selected }) => depth === 1 && selected === 0)
        .map(({ id }) => id),
    );
    for (const family of marks[0].children ?? []) {
      if (
        family.data.kind === "group" &&
        unselectedFamilies.has(family.data.id)
      ) {
        for (const { data } of family.descendants()) muted.add(data);
      }
    }
  }

  return (
    <g
      className="classification-crowns"
      data-indexed={!!grid || undefined}
      transform={sampleOverview && !grid ? "translate(10,53)" : "translate(10,10)"}
    >
      {groups.map(({ data, id, ids, name, node, selected, depth, r, x, y }) => (
        <g
          key={id}
          className="classification-crown-group"
          data-node-id={id}
          data-language-ids={sampleOverview && depth === 1 ? JSON.stringify(ids) : undefined}
          data-depth={depth}
          data-highlighted={selected > 0}
          data-muted={muted.has(data)}
          data-outline={
            insideFullCrown.has(data) || (allVisibleSelected && depth !== (focus ? 0 : 1))
              ? undefined
              : selected === ids.length
                ? "full"
                : selected > 0
                  ? "partial"
                  : undefined
          }
          role="button"
          tabIndex={-1}
          aria-label={`高亮分类 ${name}`}
          aria-pressed={selected === ids.length}
          aria-keyshortcuts="ArrowDown"
          onClick={(event) => {
            if (event.detail < 2) onSelect(id, ids, operation(event));
          }}
          onDoubleClick={() => onFocus(id)}
          onKeyDown={(event) => {
            if (event.key === "ArrowDown") {
              event.preventDefault();
              onFocus(id);
            } else if (event.key === "Enter" || event.key === " ") {
              event.preventDefault();
              onSelect(id, ids, operation(event));
            }
          }}
        >
          <title>{`${name} · ${node.glottocode} · ${ids.length} 原语言${node.parent_id && !model.parents.has(id) ? " · 上级缺失" : ""}`}</title>
          <circle cx={x} cy={y} r={r} />
        </g>
      ))}
      {marks.map(({ data, r, x, y }) => {
        if (data.kind !== "language") return null;
        const { id } = data;
        const item = model.languages.get(id)!;
        const name = item.name ?? id;
        const outlined = activeLanguageId === id || (!insideFullCrown.has(data) && !allVisibleSelected && highlighted.has(id));
        const labelLength = Math.floor(r / 3);
        const state = coverage?.byLanguage.get(id) ?? "absent";
        const custom = languageColorSegments?.get(id);
        const segments = custom?.length
          ? custom
          : [
              {
                color: coverage
                  ? classificationCoverageStyles[state].color
                  : plotColors.axis,
                label: coverage
                  ? `${coverage.label} · ${classificationCoverageStyles[state].label}`
                  : "",
              },
            ];
        return (
          <g
            key={id}
            className="classification-crown-language"
            data-language-id={id}
            data-state={coverage ? state : undefined}
            data-highlighted={highlighted.has(id) || activeLanguageId === id}
            data-muted={muted.has(data)}
            data-outline={outlined}
            transform={`translate(${x},${y})`}
            role="button"
            tabIndex={-1}
            aria-label={`高亮原语言 ${name}`}
            aria-pressed={highlighted.has(id) || activeLanguageId === id}
            onClick={(event) => {
              if (event.detail < 2)
                onChoose(id, event.currentTarget, operation(event));
            }}
            onDoubleClick={() => {
              if (onInspectLanguage) onInspectLanguage(id);
              else if (item.node_id) onFocus(item.node_id);
            }}
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                onChoose(id, event.currentTarget, operation(event));
              }
            }}
          >
            <title>
              {[name, item.glottocode, ...segments.map(({ label }) => label)]
                .filter(Boolean)
                .join(" · ")}
            </title>
            {sectors(segments, r)}
            <circle className="classification-crown-language-outline" pathLength={100} r={outlined ? r + 0.8 : r} />
            {focus && r >= 18 && (
              <text
                className="classification-crown-record-label"
                y="3"
                aria-hidden="true"
              >
                {name.length > labelLength
                  ? `${name.slice(0, labelLength - 1)}…`
                  : name}
              </text>
            )}
          </g>
        );
      })}
      {groups
        .filter(({ depth, r }) => depth === 1 && (grid || r >= 28))
        .map(({ data, id, ids, name, selected, r, x, y }) => {
          const maxLength = Math.max(8, Math.floor(r / 4));
          const count =
            selected > 0 && selected < ids.length
              ? `${selected}/${ids.length}`
              : `${ids.length}`;
          return (
            <g
              key={id}
              className="classification-crown-label"
              data-language-ids={sampleOverview ? JSON.stringify(ids) : undefined}
              data-muted={muted.has(data)}
              data-highlighted={selected > 0}
              aria-hidden="true"
              onClick={(event) => {
                if (event.detail < 2) onSelect(id, ids, operation(event));
              }}
              onDoubleClick={() => onFocus(id)}
            >
              {grid ? (
                <text x={x} y={y + grid.radius + 14} style={{ fontSize: grid.font }}>
                  <title>{name} · {count} 个语言侧对象</title>
                  {crownLines(name, grid.limit).map((line, i) =>
                    <tspan key={i} x={x} dy={i ? 13 : 0}>{line}</tspan>
                  )}
                </text>
              ) : <>
              <text x={x} y={y - r + 15}>
                {name.length > maxLength
                  ? `${name.slice(0, maxLength - 1)}…`
                  : name}
              </text>
              <text x={x} y={y + r - 5}>
                <title>{name} · {count} {sampleOverview ? "个语言侧对象" : "条来源记录"}</title>
                {count}
              </text>
              </>}
            </g>
          );
        })}
    </g>
  );
}
