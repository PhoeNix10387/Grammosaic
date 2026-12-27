import { Icon } from "../../shared/Icon";
import { useReaderControls, useReaderPlace } from "../../shared/readerPlace";
import { navigateSpatialObjects, spatialObjectKeys } from "./spatialKeyboard";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { select } from "d3-selection";
import {
  zoom as d3Zoom,
  zoomIdentity,
  zoomTransform,
  type ZoomBehavior,
} from "d3-zoom";
import { Modal } from "../../shared/Modal";
import { SampleLineage } from "./SampleLineage";
import type { components } from "../../shared/api/generated";
import {
  ClassificationCrowns,
  classificationCoverageStyles,
  type ClassificationColorSegment,
} from "./ClassificationCrowns";
import "./classification-forest.css";

export type { ClassificationColorSegment } from "./ClassificationCrowns";

type S = components["schemas"];
export type ClassificationStructure = S["ExplorationClassificationTopology"];
export type ClassificationSelectionOperation = "replace" | "toggle";
export type ClassificationCoverage = {
  label: string;
  byLanguage: ReadonlyMap<
    string,
    "usable" | "unavailable" | "unresolved" | "excluded_by_selection"
  >;
};
export type ClassificationForestModel = ReturnType<typeof classificationForest>;
type ForestPlace = {
  preferredTree: boolean | null;
  focus: string | null;
  crownFocus: string | null;
  expanded: string[];
  nodeQuery: string;
};
type Camera = {
  focus: string | null;
  size: { width: number; height: number };
  position: { x: number; y: number; k: number };
};
export const classificationStateLabel: Record<
  S["ClassificationLanguage"]["state"],
  string
> = {
  mapped: "已映射",
  missing_glottocode: "缺少 Glottocode",
  node_not_found: "分类节点未找到",
  incomplete_path: "祖先路径不完整",
};

/** Index only supplied edges and original IDs for display/selection. Missing parents
 * never become edges; language associations at internal nodes remain associations. */
export function classificationForest(value: ClassificationStructure) {
  const nodes = new Map(value.nodes.map((node) => [node.id, node]));
  if (nodes.size !== value.nodes.length)
    throw new Error("分类拓扑含重复节点。");
  const children = new Map<string, string[]>(),
    parents = new Map<string, string>();
  for (const edge of value.edges) {
    if (
      !nodes.has(edge.parent_id) ||
      !nodes.has(edge.child_id) ||
      parents.has(edge.child_id) ||
      nodes.get(edge.child_id)!.parent_id !== edge.parent_id
    )
      throw new Error("分类边与原节点身份不一致。");
    parents.set(edge.child_id, edge.parent_id);
    children.set(edge.parent_id, [
      ...(children.get(edge.parent_id) ?? []),
      edge.child_id,
    ]);
  }
  const languages = new Map(
    value.languages.map((language) => [language.language_id, language]),
  );
  if (
    languages.size !== value.languages.length ||
    value.language_count !== languages.size
  )
    throw new Error("分类语言记录身份或数量不一致。");
  const associated = new Map<string, S["ClassificationLanguage"][]>();
  for (const language of value.languages) {
    if (language.node_id !== null) {
      if (!nodes.has(language.node_id))
        throw new Error("语言分类节点未包含在返回森林中。");
      associated.set(language.node_id, [
        ...(associated.get(language.node_id) ?? []),
        language,
      ]);
    } else if (
      language.state === "mapped" ||
      language.state === "incomplete_path"
    )
      throw new Error("分类映射缺少原节点。");
  }
  const descendants = new Map<string, string[]>(),
    visiting = new Set<string>();
  const visit = (id: string): string[] => {
    const done = descendants.get(id);
    if (done) return done;
    if (visiting.has(id)) throw new Error("分类拓扑含循环。");
    visiting.add(id);
    const ids = new Set((associated.get(id) ?? []).map((l) => l.language_id));
    for (const child of children.get(id) ?? [])
      for (const lid of visit(child)) ids.add(lid);
    visiting.delete(id);
    const result = [...ids];
    descendants.set(id, result);
    return result;
  };
  for (const id of nodes.keys()) visit(id);
  const roots = new Set(value.display_root_ids);
  if (
    roots.size !== value.display_root_ids.length ||
    [...roots].some((id) => !nodes.has(id) || parents.has(id)) ||
    [...nodes.keys()].some((id) => !parents.has(id) && !roots.has(id))
  )
    throw new Error("分类森林显示起点不完整或与原边冲突。");
  return { nodes, children, parents, languages, associated, descendants };
}

/** A family overview with access to the original classification edges. */
export function ClassificationForest({
  placeKey,
  layoutKey = placeKey,
  value,
  sampleOverview,
  model,
  highlightedIds,
  activeLanguageId,
  visible = true,
  selectBranch,
  onSelectNode,
  onFocusCrown,
  chooseLanguage,
  coverage,
  languageColorSegments,
  keepLanguageListOpen = false,
  renderNodeAnnotation,
  annotationControl,
  annotationReadout,
  onInspectLanguage,
}: {
  placeKey?: string;
  layoutKey?: string;
  renderNodeAnnotation?: (nodeId: string, languageIds: string[]) => ReactNode;
  annotationControl?: ReactNode;
  annotationReadout?: ReactNode;
  onInspectLanguage?: (languageId: string) => void;
  value: ClassificationStructure;
  sampleOverview?: boolean;
  model: ClassificationForestModel;
  highlightedIds: string[] | null;
  activeLanguageId?: string;
  visible?: boolean;
  selectBranch: (ids: string[]) => void;
  coverage?: ClassificationCoverage;
  languageColorSegments?: ReadonlyMap<
    string,
    readonly ClassificationColorSegment[]
  >;
  keepLanguageListOpen?: boolean;
  onFocusCrown?: (id: string | null, languageIds: string[]) => void;
  onSelectNode?: (
    nodeId: string,
    ids: string[],
    operation?: ClassificationSelectionOperation,
  ) => void;
  chooseLanguage: (
    id: string,
    trigger: HTMLElement | SVGElement,
    operation?: ClassificationSelectionOperation,
  ) => void;
}) {
  const canvas = useRef<SVGSVGElement>(null);
  const drawing = useRef<SVGGElement>(null);
  // Recolouring the same population keeps its open branches and representation.
  // Measurements may still have their own camera and search page.
  const [saved, remember] = useReaderPlace<ForestPlace>("forest:" + layoutKey);
  const singlePath =
    value.languages.length === 1 &&
    value.languages[0].node_id !== null &&
    value.display_root_ids.length === 1 &&
    model.nodes.size > 0 &&
    [...model.children.values()].every((ids) => ids.length === 1);
  const [preferredTree, setTree] = useState(saved?.preferredTree ?? null);
  const tree = preferredTree ?? (singlePath && !coverage && !languageColorSegments?.size && !renderNodeAnnotation);
  const [camera, rememberCamera] = useReaderPlace<Camera>(
    (tree ? "edges:" : "crowns:") + placeKey,
  );
  const [size, setSize] = useState(camera?.size ?? { width: 700, height: 500 });
  useEffect(() => {
    if (!canvas.current || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width && entry.contentRect.height)
        setSize({
          width: entry.contentRect.width,
          height: entry.contentRect.height,
        });
    });
    observer.observe(canvas.current);
    return () => observer.disconnect();
  }, [visible, tree, model, value.language_count]);
  const sampleCount = (id: string) => {
    const ids = model.descendants.get(id) ?? [];
    return coverage
      ? ids.filter((language) => coverage.byLanguage.get(language) === "usable")
          .length
      : ids.length;
  };
  const ordered = (ids: string[]) =>
    [...ids].sort(
      (a, b) =>
        sampleCount(b) - sampleCount(a) ||
        (model.descendants.get(b)?.length ?? 0) -
          (model.descendants.get(a)?.length ?? 0) ||
        (model.nodes.get(a)!.name ?? a).localeCompare(
          model.nodes.get(b)!.name ?? b,
        ),
    );
  const [focus, setFocus] = useState<string | null>(saved?.focus ?? null);
  const [crownFocus, setCrownFocus] = useState<string | null>(saved?.crownFocus ?? null);
  const [focusRequest, setFocusRequest] = useState(0);
  const [expanded, setExpanded] = useState<Set<string>>(() => {
    if (saved) return new Set(saved.expanded.filter(id => model.children.has(id)));
    const result = new Set<string>();
    const largest = ordered(value.display_root_ids)[0];
    // Open the first genuine fork, without automatically opening child clades.
    // Short unary stems are classification paths, not additional branching.
    let current = largest;
    for (let depth = 0; current && depth < 5; depth++) {
      const children = ordered(model.children.get(current) ?? []);
      if (!children.length) break;
      result.add(current);
      if (children.length !== 1) break;
      current = children[0];
    }
    return result;
  });
  const zoomBehavior = useRef<ZoomBehavior<SVGSVGElement, unknown> | null>(
    null,
  );
  const [panel, setPanel] = useState<
    "find" | "unknown" | "source" | "records" | "coverage" | null
  >(null);
  useEffect(() => {
    if (!visible) setPanel(null);
  }, [visible]);
  const [coverageNode, setCoverageNode] = useState<string | null>(null);
  // Keep a search and its page, but never reopen a modal on a hidden work page.
  const list = panel === "coverage" ? coverageNode : panel === "records" ? focus : null;
  const [{ query, page }, changeSearch] = useReaderControls(
    "languages:" + placeKey + ":" + panel + ":" + list, { query: "", page: 0 },
  );
  const [nodeQuery, setNodeQuery] = useState(saved?.nodeQuery ?? "");
  const originalBranches = useRef(expanded);
  useEffect(() => {
    if (!saved && preferredTree === null && !focus && !crownFocus && !nodeQuery &&
        expanded === originalBranches.current) return;
    if (layoutKey) remember({
      preferredTree, focus, crownFocus, nodeQuery,
      expanded: [...expanded].filter(id => model.children.has(id)),
    });
  }, [layoutKey, remember, preferredTree, focus, crownFocus, nodeQuery, expanded]);
  const view = useRef({ x: 0, y: 0, k: 1 });
  const capture = useRef<(position: Camera["position"]) => void>(() => {});
  const setView = (
    update:
      | typeof view.current
      | ((old: typeof view.current) => typeof view.current),
    manual = true,
  ) => {
    const next = typeof update === "function" ? update(view.current) : update;
    view.current = next;
    if (manual) capture.current(next);
    const transform = zoomIdentity.translate(next.x, next.y).scale(next.k);
    if (canvas.current && zoomBehavior.current)
      select(canvas.current).call(zoomBehavior.current.transform, transform);
    else select(drawing.current).attr("transform", transform.toString());
  };
  const highlighted = new Set(highlightedIds ?? []);
  const [showPaths, setShowPaths] = useState(false);
  const pathsTrigger = useRef<HTMLButtonElement>(null);
  const pathsOpen = sampleOverview && showPaths && highlighted.size > 0;
  useEffect(() => {
    if (!highlightedIds?.length) setShowPaths(false);
  }, [highlightedIds?.length]);
  const navigate = (id: string | null) => {
    setFocus(id);
    if (!tree) {
      if (id && !model.descendants.get(id)?.length) setTree(true);
      else setCrownFocus(id);
    }
    setPanel(null);
    if (id)
      setExpanded((current) => {
        const next = new Set(current);
        for (
          let ancestor: string | undefined = id;
          ancestor;
          ancestor = model.parents.get(ancestor)
        )
          next.add(ancestor);
        return next;
      });
    setFocusRequest((request) => request + 1);
  };
  const lastLanguage = useRef(saved && activeLanguageId &&
    model.languages.get(activeLanguageId)?.node_id === saved.focus ? activeLanguageId : undefined);
  useEffect(() => {
    if (!visible || lastLanguage.current === activeLanguageId) return;
    lastLanguage.current = activeLanguageId;
    if (!activeLanguageId) return;
    const language = model.languages.get(activeLanguageId);
    setFocus(language?.node_id ?? null);
    setCrownFocus((current) =>
      current && model.descendants.get(current)?.includes(activeLanguageId)
        ? current
        : null,
    );
    if (!keepLanguageListOpen) setPanel(null);
    setExpanded((current) => {
      const next = new Set(current);
      for (
        let id: string | undefined = language?.node_id ?? undefined;
        id;
        id = model.parents.get(id)
      )
        next.add(id);
      return next;
    });
    setFocusRequest((request) => request + 1);
  }, [activeLanguageId, model, visible, value.languages, keepLanguageListOpen]);
  const currentFocus = focus && model.nodes.has(focus) ? focus : null;
  const currentCrownFocus =
    crownFocus && model.descendants.get(crownFocus)?.length ? crownFocus : null;

  const positions = new Map<string, { x: number; y: number }>();
  const shownEdges: { parent: string; child: string }[] = [];
  // Each real root starts a separate tree; visible leaves determine its span.
  // A label occupies the space above its outgoing branch, annotations below it.
  let treeY = 136;
  for (const root of tree ? ordered(value.display_root_ids) : []) {
    let row = 0;
    const local = new Map<string, { x: number; y: number }>();
    const position = (id: string, depth: number): number => {
      const children =
        singlePath || expanded.has(id)
          ? ordered(model.children.get(id) ?? [])
          : [];
      const ys = children.map((child) => {
        shownEdges.push({ parent: id, child });
        return position(child, depth + 1);
      });
      const y = ys.length ? (ys[0] + ys[ys.length - 1]) / 2 : row++ * 62;
      local.set(
        id,
        singlePath
          ? { x: 42, y: treeY + depth * 63 }
          : { x: 32 + depth * 230, y: treeY + y },
      );
      return y;
    };
    position(root, 0);
    for (const [id, point] of local) positions.set(id, point);
    treeY += Math.max(1, row) * 62 + 32;
  }
  const leadingRoot = tree ? ordered(value.display_root_ids)[0] : undefined;
  const fitTree = (root: string | undefined) => {
    const points: { x: number; y: number }[] = [];
    const visit = (id: string) => {
      const point = positions.get(id);
      if (!point) return;
      points.push(point);
      if (singlePath || expanded.has(id))
        for (const child of model.children.get(id) ?? []) visit(child);
    };
    if (root) visit(root);
    if (!points.length) return { x: 0, y: 0, k: 1 };
    const minX = Math.min(...points.map((point) => point.x)) - 12;
    const maxX = Math.max(...points.map((point) => point.x)) + 220;
    const minY = Math.min(...points.map((point) => point.y)) - 28;
    const maxY = Math.max(...points.map((point) => point.y)) + 36;
    const top = 110,
      bottom = Math.max(top + 80, size.height - 24);
    const k = Math.max(
      0.85,
      Math.min(
        1,
        (size.width - 40) / (maxX - minX),
        (bottom - top) / (maxY - minY),
      ),
    );
    let y = top - minY * k;
    const rootY = positions.get(root!)!.y * k + y;
    // If a very wide clade cannot fit legibly, retain its actual root on screen.
    if (rootY > bottom - 30) y -= rootY - (top + bottom) / 2;
    return {
      x:
        (singlePath ? Math.max(30, (size.width - 240 * k) / 2) : 20) - minX * k,
      y,
      k,
    };
  };
  const homeView = tree ? fitTree(leadingRoot) : zoomIdentity;
  const previousFrame = useRef<{
    size: typeof size; fit: typeof view.current;
    tree: boolean; focus: string | null; request: number; placeKey?: string;
  }>(null);
  const viewFocus = tree ? currentFocus : currentCrownFocus;
  capture.current = ({ x, y, k }) => {
    if (placeKey) rememberCamera({ size, focus: viewFocus, position: { x, y, k } });
  };
  useEffect(() => {
    const fit = tree ? fitTree(currentFocus ?? leadingRoot) : zoomIdentity;
    const previous = previousFrame.current;
    previousFrame.current = { size, fit, tree, focus: viewFocus, request: focusRequest, placeKey };
    const switching = !previous || previous.tree !== tree || previous.placeKey !== placeKey;
    const restore = switching && camera?.focus === viewFocus ? camera : undefined;
    const { x, y, k } = restore?.position ?? view.current;
    if (!restore && (switching || previous.focus !== viewFocus || previous.request !== focusRequest ||
        (x === previous.fit.x && y === previous.fit.y && k === previous.fit.k))) {
      setView(fit, !!previous && !switching && previous.request !== focusRequest);
      return;
    }
    // A refresh of the same sample is not a navigation. Branch coordinates
    // are fixed, whereas crown packing is relative to the available pane.
    const before = restore?.size ?? previous!.size;
    setView({
      k,
      x: tree ? x + (size.width - before.width) / 2 : x * size.width / before.width,
      y: tree ? y + (size.height - before.height) / 2 : y * size.height / before.height,
    }, false);
  }, [placeKey, tree, viewFocus, focusRequest, size.width, size.height]);
  useEffect(() => {
    const element = canvas.current;
    if (!element || !visible) return;
    const controller = d3Zoom<SVGSVGElement, unknown>()
      .extent([
        [0, 0],
        [size.width, size.height],
      ])
      .scaleExtent([0.2, 4])
      .clickDistance(5)
      .filter(
        (event) =>
          !event.button &&
          !event.ctrlKey &&
          !event.metaKey &&
          event.type !== "dblclick" &&
          (event.type === "wheel" ||
            !(event.target as Element).closest('[role="button"]')),
      )
      .on("zoom.forest", (event) => {
        view.current = {
          x: event.transform.x,
          y: event.transform.y,
          k: event.transform.k,
        };
        if (event.sourceEvent) capture.current(view.current);
        // D3 owns only the camera transform. Pan/zoom must not recompute the
        // whole forest's original-unit summaries on every pointer event.
        select(drawing.current).attr("transform", event.transform.toString());
      });
    zoomBehavior.current = controller;
    select(element).call(controller).on("dblclick.zoom", null);
    return () => {
      select(element).on(".zoom", null);
      controller.on(".forest", null);
      zoomBehavior.current = null;
    };
  }, [visible, tree, model, size, value.language_count]);
  useEffect(() => {
    if (!canvas.current || !zoomBehavior.current) return;
    const current = zoomTransform(canvas.current);
    const next = view.current;
    if (current.x !== next.x || current.y !== next.y || current.k !== next.k)
      select(canvas.current).call(
        zoomBehavior.current.transform,
        zoomIdentity.translate(next.x, next.y).scale(next.k),
      );
  }, [size, visible, tree, model, value.language_count]);
  const path: string[] = [];
  for (
    let id: string | undefined = currentFocus ?? undefined;
    id;
    id = model.parents.get(id)
  )
    path.unshift(id);
  const matchingNodes = nodeQuery.trim()
    ? [...model.nodes.values()].filter((node) =>
        `${node.name ?? ""} ${node.glottocode}`
          .toLocaleLowerCase()
          .includes(nodeQuery.trim().toLocaleLowerCase()),
      )
    : [];
  const name = (id: string) =>
    model.nodes.get(id)!.name ?? model.nodes.get(id)!.glottocode;
  const zoom = (factor: number) =>
    setView((old) => {
      const k = Math.max(0.2, Math.min(4, old.k * factor));
      return {
        k,
        x: size.width / 2 - (size.width / 2 - old.x) * k / old.k,
        y: size.height / 2 - (size.height / 2 - old.y) * k / old.k,
      };
    });
  const coverageCounts = (ids: string[]) => {
    const counts = {
      usable: 0,
      unavailable: 0,
      unresolved: 0,
      excluded_by_selection: 0,
      absent: 0,
    };
    for (const id of ids) counts[coverage?.byLanguage.get(id) ?? "absent"]++;
    return counts;
  };
  const countsLabel = (ids: string[]) =>
    Object.entries(coverageCounts(ids))
      .filter(
        ([state, count]) => state !== "excluded_by_selection" || count > 0,
      )
      .map(
        ([state, count]) =>
          `${classificationCoverageStyles[state as keyof typeof classificationCoverageStyles].label} ${count}`,
      )
      .join(" · ");
  const openCoverage = (id: string) => {
    setCoverageNode(id);
    setPanel("coverage");
  };
  const rootIds = value.display_root_ids.filter(
    (id) => model.descendants.get(id)!.length > 0,
  );
  let crownRoot = currentCrownFocus;
  while (crownRoot && model.parents.has(crownRoot))
    crownRoot = model.parents.get(crownRoot)!;
  const navigationFocus = tree ? currentFocus : currentCrownFocus;
  const switchTree = (
    <button
      type="button"
      onClick={() => {
        setTree(!tree);
        if (!tree && !currentFocus && currentCrownFocus) setFocus(currentCrownFocus);
      }}
    >
      {tree ? "冠图概览" : "原分类边"}
    </button>
  );
  const matches = (item: S["ClassificationLanguage"]) =>
    `${item.name ?? ""} ${item.language_id} ${item.glottocode ?? ""}`
      .toLowerCase()
      .includes(query.toLowerCase());
  const records =
    panel === "coverage"
      ? (model.descendants.get(coverageNode ?? "") ?? [])
          .map((id) => model.languages.get(id)!)
          .filter(matches)
      : panel === "unknown"
        ? value.languages.filter((item) => item.state !== "mapped")
        : panel === "find"
          ? value.languages.filter((item) =>
              `${item.name ?? ""} ${item.language_id} ${item.glottocode ?? ""}`
                .toLowerCase()
                .includes(query.toLowerCase()),
            )
          : (model.associated.get(currentFocus ?? "") ?? []);
  const recordPage = Math.min(page, Math.max(0, Math.ceil(records.length / 6) - 1));
  const node = (id: string, x: number, y: number) => {
    const ids = model.descendants.get(id)!;
    const current = model.nodes.get(id)!;
    const hasChildren = !!model.children.get(id)?.length;
    const button = (
      label: string,
      action: () => void,
      glyph: string,
      offset: number,
    ) => (
      <g
        role="button"
        tabIndex={-1}
        aria-label={label}
        className="classification-svg-control"
        transform={`translate(${offset},20)`}
        onClick={action}
        onKeyDown={(event) => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            action();
          }
        }}
      >
        <circle r="9" />
        <text textAnchor="middle" dy="4">
          {glyph}
        </text>
      </g>
    );
    return (
      <g
        key={id}
        data-node-id={id}
        transform={`translate(${x},${y})`}
        className="classification-tree-node"
        data-language-id={sampleOverview && ids.length === 1 ? ids[0] : undefined}
        data-highlighted={ids.some((lid) => highlighted.has(lid))}
      >
        <title>
          {name(id)} · {current.glottocode} · {ids.length} 原语言
        </title>
        <g
          role="button"
          tabIndex={-1}
          aria-label={`高亮分类 ${name(id)}`}
          aria-pressed={
            ids.length > 0 && ids.every((lid) => highlighted.has(lid))
          }
          className="classification-node-select"
          onClick={(event) =>
            onSelectNode
              ? onSelectNode(
                  id,
                  ids,
                  event.shiftKey || event.ctrlKey || event.metaKey
                    ? "toggle"
                    : "replace",
                )
              : selectBranch(ids)
          }
          onKeyDown={(event) => {
            if (event.key === "Enter" || event.key === " ") {
              event.preventDefault();
              onSelectNode
                ? onSelectNode(id, ids, event.shiftKey ? "toggle" : "replace")
                : selectBranch(ids);
            }
          }}
        >
          {hasChildren && !singlePath && !expanded.has(id) ? (
            <path className="classification-clade" d="M-4,-7 L12,0 L-4,7 Z" />
          ) : (
            <circle className="classification-node-dot" r="4" />
          )}
          <text className="classification-node-label" x="10" y="-9">
            {name(id).length > 25 ? `${name(id).slice(0, 24)}…` : name(id)}
          </text>
          <text className="classification-node-count" x="10" y="13">
            {singlePath ? current.glottocode : `${ids.length} 原语言`}
            {current.parent_id && !model.parents.has(id) ? " · 上级缺失" : ""}
          </text>
        </g>
        {!singlePath &&
          button(`聚焦分类 ${name(id)}`, () => navigate(id), "↳", 174)}
        {!singlePath &&
          hasChildren &&
          button(
            `${expanded.has(id) ? "收起" : "展开"}分类 ${name(id)}`,
            () =>
              setExpanded((old) => {
                const next = new Set(old);
                if (next.has(id)) next.delete(id);
                else next.add(id);
                return next;
              }),
            expanded.has(id) ? "−" : "+",
            198,
          )}
        {!!model.associated.get(id)?.length &&
          button(
            `查看关联原记录 ${name(id)}`,
            () => {
              const records = model.associated.get(id)!;
              if (onInspectLanguage && records.length === 1) {
                setPanel(null);
                onInspectLanguage(records[0].language_id);
                return;
              }
              setFocus(id);
              setPanel("records");
            },
            "◎",
            150,
          )}
        {renderNodeAnnotation && (
          <g transform="translate(10,23)">{renderNodeAnnotation(id, ids)}</g>
        )}
        {coverage && !renderNodeAnnotation && (
          <g
            role="button"
            tabIndex={-1}
            transform="translate(10,23)"
            aria-label={`${name(id)} · ${coverage.label} · ${countsLabel(ids)}`}
            onClick={() => openCoverage(id)}
            onKeyDown={(event) => {
              if (event.key === "Enter") openCoverage(id);
            }}
          >
            {Object.entries(coverageCounts(ids)).map(
              ([state, count], index, entries) => (
                <rect
                  key={state}
                  data-state={state}
                  fill={
                    classificationCoverageStyles[
                      state as keyof typeof classificationCoverageStyles
                    ].color
                  }
                  x={
                    (entries
                      .slice(0, index)
                      .reduce((sum, [, n]) => sum + n, 0) /
                      Math.max(ids.length, 1)) *
                    96
                  }
                  width={(count / Math.max(ids.length, 1)) * 96}
                  height="5"
                />
              ),
            )}
          </g>
        )}
      </g>
    );
  };
  return (
    <section
      className="classification-forest"
      data-view={tree ? "edges" : "crowns"}
      data-sample={sampleOverview}
      data-paths={pathsOpen || undefined}
      aria-label="Glottolog 分类森林"
    >
      {value.language_count > 0 && (
        <div className="classification-overlay">
          <div
            className="classification-tools classification-toolbar"
            role="toolbar"
            aria-label="分类树工具"
          >
            <button
              type="button"
              title="返回森林"
              aria-label="返回森林"
              onClick={() => {
                navigate(null);
                if (!tree && !sampleOverview) onFocusCrown?.(null, []);
              }}
            >
              <Icon name="home" size={15} />
            </button>
            <button
              type="button"
              title="分类树放大"
              aria-label="分类树放大"
              onClick={() => zoom(1.25)}
            >
              <Icon name="plus" size={15} />
            </button>
            <button
              type="button"
              title="分类树缩小"
              aria-label="分类树缩小"
              onClick={() => zoom(0.8)}
            >
              <Icon name="minus" size={15} />
            </button>
            <button
              type="button"
              title="适合视图"
              aria-label="适合视图"
              onClick={() =>
                setView(
                  tree ? fitTree(currentFocus ?? leadingRoot) : zoomIdentity,
                )
              }
            >
              <Icon name="expand" size={15} />
            </button>
            {sampleOverview && switchTree}
            <details className="classification-more">
              <summary aria-label="其他分类操作" title="其他分类操作">
                <Icon name="more" size={15} />
              </summary>
              <div>
                {" "}
                <button
                  type="button"
                  title="上一级"
                  aria-label="上一级"
                  disabled={!navigationFocus}
                  onClick={() =>
                    navigate(model.parents.get(navigationFocus!) ?? null)
                  }
                >
                  ↑
                </button>
                <button
                  type="button"
                  title="查找语言"
                  aria-label="查找语言"
                  onClick={() => {
                    setPanel("find");
                  }}
                >
                  ⌕
                </button>
                {value.unknown_language_count > 0 && (
                  <button
                    type="button"
                    title={`未完整映射 · ${value.unknown_language_count}`}
                    aria-label={`未完整映射 · ${value.unknown_language_count}`}
                    onClick={() => {
                      setPanel("unknown");
                    }}
                  >
                    ? {value.unknown_language_count}
                  </button>
                )}
                <button
                  type="button"
                  title="原分类依据"
                  aria-label="原分类依据"
                  onClick={() => setPanel("source")}
                >
                  ⓘ
                </button>
                {!sampleOverview && switchTree}
                {!tree && rootIds.length > 0 && (
                  <select
                    className="classification-root-picker"
                    aria-label="选择分类起点"
                    value={crownRoot ?? ""}
                    onChange={(event) => navigate(event.target.value || null)}
                  >
                    <option value="">全部分类起点</option>
                    {rootIds.map((id) => (
                      <option key={id} value={id}>
                        {name(id)} · {model.descendants.get(id)!.length}
                        {model.nodes.get(id)!.parent_id ? " · 上级缺失" : ""}
                      </option>
                    ))}
                  </select>
                )}
                <details className="classification-search">
                  <summary>查找分类</summary>
                  <div className="classification-find-node">
                    <input
                      type="search"
                      aria-label="查找分类名称或 Glottocode"
                      placeholder="分类名称或 Glottocode"
                      value={nodeQuery}
                      onChange={(event) => setNodeQuery(event.target.value)}
                    />
                    {nodeQuery.trim() && matchingNodes.length > 0 && (
                      <select
                        aria-label="直达分类"
                        value=""
                        onChange={(event) => {
                          navigate(event.target.value);
                          setNodeQuery("");
                        }}
                      >
                        <option value="" disabled>
                          选择匹配分类…
                        </option>
                        {matchingNodes.slice(0, 20).map((node) => (
                          <option key={node.id} value={node.id}>
                            {node.name ?? node.glottocode} · {node.glottocode}
                          </option>
                        ))}
                      </select>
                    )}
                    {nodeQuery.trim() && (
                      <small role="status">
                        {matchingNodes.length
                          ? `${matchingNodes.length} 个匹配${matchingNodes.length > 20 ? " · 显示前20项，请缩小查询" : ""}`
                          : "没有匹配的分类"}
                      </small>
                    )}
                  </div>
                </details>
              </div>
            </details>
            {sampleOverview && highlighted.size > 0 && (
              <button
                type="button"
                className="sample-branch-trigger"
                ref={pathsTrigger}
                onClick={() => setShowPaths(true)}
              >
                展开所选分支
              </button>
            )}
            {!sampleOverview && !!highlightedIds?.length && (
              <button
                type="button"
                title="清除分类高亮"
                aria-label="清除分类高亮"
                onClick={() => selectBranch([])}
              >
                ×
              </button>
            )}
          </div>
          {annotationControl && (
            <div className="classification-annotation-control">
              {annotationControl}
            </div>
          )}
          {!tree && coverage && !languageColorSegments && (
            <div
              className="classification-crown-legend"
              aria-label={coverage.label}
            >
              <span>{coverage.label}</span>
              {Object.entries(classificationCoverageStyles).map(
                ([state, { color, label }]) => (
                  <span key={state}>
                    <i aria-hidden="true" style={{ background: color }} />
                    {label}
                  </span>
                ),
              )}
            </div>
          )}
          <nav className="classification-path" aria-label="分类祖先路径">
            {path.length > 3 && (
              <select
                aria-label="选择祖先分类"
                value=""
                onChange={(event) => navigate(event.target.value)}
              >
                <option value="" disabled>
                  更早的祖先…
                </option>
                {path.slice(0, -3).map((id) => (
                  <option key={id} value={id}>
                    {name(id)}
                  </option>
                ))}
              </select>
            )}
            {path.slice(-3).map((id) => (
              <button key={id} type="button" onClick={() => navigate(id)}>
                {name(id)}
              </button>
            ))}
          </nav>
        </div>
      )}
      {value.language_count === 0 ? (
        <p className="classification-empty">暂无语言记录</p>
      ) : !tree && !rootIds.length ? (
        <p className="classification-empty">暂无分类节点</p>
      ) : (
        <svg
          className="classification-canvas"
          ref={canvas}
          viewBox={`0 0 ${size.width} ${size.height}`}
          tabIndex={0}
          role="group"
          aria-description={spatialObjectKeys}
          aria-label={`${tree ? "分类树" : "分类冠图"}画布；方向键平移，加减键缩放，Home 复位`}
          onKeyDown={(event) => {
            if (navigateSpatialObjects(event)) return;
            if (
              event.target !== event.currentTarget ||
              event.ctrlKey ||
              event.metaKey
            )
              return;
            const delta: Record<string, [number, number]> = {
              ArrowLeft: [40, 0],
              ArrowRight: [-40, 0],
              ArrowUp: [0, 40],
              ArrowDown: [0, -40],
            };
            if (delta[event.key]) {
              event.preventDefault();
              const [x, y] = delta[event.key];
              setView((old) => ({ ...old, x: old.x + x, y: old.y + y }));
            } else if (["+", "=", "-", "Home"].includes(event.key)) {
              event.preventDefault();
              if (event.key === "Home") setView(homeView);
              else zoom(event.key === "-" ? 0.8 : 1.25);
            }
          }}
        >
          <g ref={drawing}>
            {!tree && (
              <ClassificationCrowns
                model={model}
                sampleOverview={sampleOverview}
                roots={value.display_root_ids}
                focus={currentCrownFocus}
                size={size}
                highlighted={highlighted}
                activeLanguageId={activeLanguageId}
                coverage={coverage}
                languageColorSegments={languageColorSegments}
                onFocus={(id) => {
                  navigate(id);
                  onFocusCrown?.(id, model.descendants.get(id) ?? []);
                }}
                onSelect={(id, ids, operation) =>
                  onSelectNode
                    ? onSelectNode(id, ids, operation)
                    : selectBranch(ids)
                }
                onChoose={chooseLanguage}
                onInspectLanguage={onInspectLanguage}
              />
            )}
            {tree &&
              shownEdges.map(({ parent, child }) => {
                const a = positions.get(parent)!,
                  b = positions.get(child)!;
                return (
                  <path
                    key={child}
                    data-parent-id={parent}
                    data-child-id={child}
                    className="classification-edge"
                    d={
                      singlePath
                        ? `M${a.x},${a.y} V${b.y}`
                        : `M${a.x},${a.y} C${a.x + 115},${a.y} ${b.x - 115},${b.y} ${b.x},${b.y}`
                    }
                  />
                );
              })}
            {tree && [...positions].map(([id, p]) => node(id, p.x, p.y))}
          </g>
        </svg>
      )}
      {sampleOverview && !pathsOpen && !tree && rootIds.length > 0 && (
        <div className="sample-forest-count">
          Glottolog · {currentCrownFocus ? name(currentCrownFocus) : `${rootIds.length} 个分类起点`}
          {value.unknown_language_count > 0 && (
            <button type="button" onClick={() => setPanel("unknown")}>
              {value.unknown_language_count} 种未完整映射
            </button>
          )}
        </div>
      )}
      {pathsOpen && (
        <SampleLineage
          selected={highlighted}
          model={model}
          segments={languageColorSegments}
          close={() => {
            setShowPaths(false);
            requestAnimationFrame(() => pathsTrigger.current?.focus());
          }}
        />
      )}
      {annotationReadout && (
        <aside className="classification-annotation-readout">
          {annotationReadout}
        </aside>
      )}
      {visible && panel !== null && (
        <Modal
          title={
            panel === "coverage"
              ? `${coverageNode ? name(coverageNode) : "分类"} · ${coverage?.label}`
              : panel === "source"
                ? "原分类依据"
                : panel === "find"
                  ? "查找语言"
                  : panel === "unknown"
                    ? "未完整映射的原语言"
                    : `${currentFocus ? name(currentFocus) : "当前分类"} · 对应原语言`
          }
          close={() => setPanel(null)}
          layout="reading"
          className="research-detail-window"
        >
          {panel === "source" ? (
            <div className="classification-record-panel">
              <p>
                显示起点包括完整分类根和断点后的片段。原语言可对应内部节点，同一节点也可关联多条原语言。冠图按现有分类嵌套，省略无分叉路径和未聚焦的深层分支；每条原语言的圆等大，圆间距离没有分类距离或枝长含义。
              </p>
              <pre>
                {JSON.stringify(
                  {
                    source: value.glottolog_source,
                    content_id: value.glottolog_table_content_id,
                    missing_node_ids: value.missing_node_ids,
                  },
                  null,
                  2,
                )}
              </pre>
            </div>
          ) : (
            <div className="classification-record-panel">
              {panel === "coverage" && (
                <p>
                  {countsLabel(model.descendants.get(coverageNode ?? "") ?? [])}
                </p>
              )}
              {(panel === "find" || panel === "coverage") && (
                <label>
                  查找原语言
                  <input
                    value={query}
                    onChange={(event) => {
                      changeSearch({ query: event.target.value, page: 0 });
                    }}
                  />
                </label>
              )}
              {panel === "unknown" && (
                <strong>
                  未完整映射的原语言 · {value.unknown_language_count}
                </strong>
              )}
              {records.length > 0 && (
                <>
                  <span>对应原语言 · {records.length}</span>
                  <ul>
                    {records
                      .slice(recordPage * 6, recordPage * 6 + 6)
                      .map((language) => (
                        <li key={language.language_id}>
                          <button
                            type="button"
                            data-language-id={language.language_id}
                            aria-pressed={
                              activeLanguageId === language.language_id
                            }
                            data-highlighted={highlighted.has(
                              language.language_id,
                            )}
                            onClick={(event) => {
                              const operation =
                                event.shiftKey || event.ctrlKey || event.metaKey
                                  ? "toggle"
                                  : "replace";
                              if (
                                operation === "replace" &&
                                !keepLanguageListOpen
                              )
                                setPanel(null);
                              chooseLanguage(
                                language.language_id,
                                event.currentTarget,
                                operation,
                              );
                            }}
                          >
                            {language.name ?? language.language_id}
                          </button>
                          {onInspectLanguage && (
                            <button
                              type="button"
                              aria-label={`查看原记录 ${language.name ?? language.language_id}`}
                              onClick={() => {
                                setPanel(null);
                                onInspectLanguage(language.language_id);
                              }}
                            >
                              查看原记录
                            </button>
                          )}
                          <small>
                            {coverage && (
                              <span
                                className="classification-coverage-status"
                                data-state={
                                  coverage.byLanguage.get(
                                    language.language_id,
                                  ) ?? "absent"
                                }
                              >
                                {
                                  classificationCoverageStyles[
                                    coverage.byLanguage.get(
                                      language.language_id,
                                    ) ?? "absent"
                                  ].label
                                }{" "}
                                ·{" "}
                              </span>
                            )}
                            {classificationStateLabel[language.state]} ·{" "}
                            {language.language_id} ·{" "}
                            {language.glottocode ?? "无 Glottocode"}
                            {language.missing_node_ids.length > 0
                              ? ` · 缺失节点：${language.missing_node_ids.join("、")}`
                              : ""}
                          </small>
                        </li>
                      ))}
                  </ul>
                </>
              )}
              {records.length > 6 && (
                <div className="classification-tools">
                  <button
                    type="button"
                    disabled={recordPage === 0}
                    onClick={() => changeSearch({ page: recordPage - 1 })}
                  >
                    上一组语言
                  </button>
                  <span>
                    {recordPage * 6 + 1}–
                    {Math.min(records.length, recordPage * 6 + 6)} /{" "}
                    {records.length}
                  </span>
                  <button
                    type="button"
                    disabled={(recordPage + 1) * 6 >= records.length}
                    onClick={() => changeSearch({ page: recordPage + 1 })}
                  >
                    下一组语言
                  </button>
                </div>
              )}
            </div>
          )}
        </Modal>
      )}
    </section>
  );
}
