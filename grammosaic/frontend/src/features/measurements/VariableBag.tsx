import {
  databaseName,
  materialExcluded,
  materialScopeText,
  readingLabel,
  sourceNumber,
  type MaterialReadingSummary,
} from "../../shared/materials";
import { operationId } from "../../shared/api/client";
import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import type { CardRef } from "../../shared/contracts";
import type { Study } from "../../shared/study";
import { workspaceApi, type Material } from "../../shared/api/workspace";
import { Icon } from "../../shared/Icon";
import { Modal } from "../../shared/Modal";
import {
  allowResearchAttachmentDrop,
  CiteSelection,
  hasResearchElementDrag,
  readResearchElementsDrop,
  writeResearchElementsDrag,
} from "../../shared/ResearchElement";
import { droppedMaterials } from "./droppedMaterials";
import { FileShelf } from "../files/FileShelf";
import { Readings } from "../knowledge/Readings";
import { EvidenceReader, type Location } from "../evidence/EvidenceReader";
import { LiteratureShelf } from "../sources/LiteratureShelf";
import { TransformProvenance } from "../analysis/TransformEditor";
import "./VariableBag.css";

import { TableBrowser, type TableActions } from "../../app/TableBrowser";

const groups = ["全部", "语言", "社会", "加工产物"] as const;
type Group = (typeof groups)[number];
const allMaterialTabs = ["variables", "tables", "literature", "files", "readings"] as const;
const tabLabels = {
  variables: "变量",
  tables: "数据表",
  literature: "文献",
  files: "文件",
  readings: "笔记",
};
type MaterialTab = (typeof allMaterialTabs)[number];
const identity = (measurement: Material) => measurement.id;
// A name may change while a selection is off screen. Its reading may not.
const selectionEntry = (item: Material) => [
  item.id,
  item.adoption?.digest ?? JSON.stringify([item.measurement, item.scope, item.included_codes]),
] as const;
const naturalOrder = new Intl.Collator("en", {
  numeric: true,
  sensitivity: "base",
});

type Props = {
  study: Study;
  cards: CardRef[];
  openCard: (card: CardRef, materialId: string) => void;
  onExplore?: (materialIds: string[]) => void;
  onAddToExploration?: (materials: Material[]) => void;
  onProcess?: (materialIds: string[]) => void;
  discover: () => void;
  focusMaterials?: string[];
  openSource?: (source: { document_id: string; release: string }) => void;
  embedded?: boolean;
  tableActions?: TableActions;
  visible?: boolean;
  entry?: { tab: MaterialTab; serial: number };
  onLocate?: (material: Material) => void;
  readings?: ReadonlyMap<string, MaterialReadingSummary>;
};

// Open each reader on demand and retain its local search, draft and scroll position.
function MaterialPanel({
  id,
  active,
  children,
}: {
  id: string;
  active: boolean;
  children: ReactNode;
}) {
  const [visited, setVisited] = useState(active);
  useLayoutEffect(() => {
    if (active) setVisited(true);
  }, [active]);
  return (
    <div
      className="bag-tab-content"
      id={`${id}-panel`}
      role="tabpanel"
      aria-labelledby={id}
      hidden={!active}
    >
      {(active || visited) && children}
    </div>
  );
}

export function VariableBag(props: Props) {
  return <MaterialsBrowser key={props.study.server.id} {...props} />;
}

function MaterialsBrowser({
  study,
  cards,
  openCard,
  onExplore,
  onAddToExploration,
  onProcess,
  discover,
  focusMaterials,
  openSource,
  embedded = false,
  tableActions,
  visible = true,
  entry,
  onLocate,
  readings,
}: Props) {
  const materialTabs = tableActions ? allMaterialTabs : allMaterialTabs.filter(k => k !== "tables");
  const Container = embedded ? "div" : "aside";
  // Resolve an explicit entry before mounting a reader. Switching tabs in the
  // browser itself stays in effect until the next navigation request.
  const [localTab, setLocalTab] = useState<{
    value: MaterialTab;
    entry?: Props["entry"];
  }>();
  const tab =
    localTab &&
    localTab.entry?.serial === entry?.serial &&
    localTab.entry?.tab === entry?.tab
      ? localTab.value
      : (entry?.tab ?? "variables");
  const [reading, setReading] = useState<Location>();
  const tabsId = useId();
  const tooltipId = useId();
  const [tooltip, setTooltip] = useState<{
    text: string;
    left: number;
    top: number;
  } | null>(null);
  const tooltipView = tooltip && (
    <div
      id={tooltipId}
      role="tooltip"
      className="bag-tooltip"
      style={{ left: tooltip.left, top: tooltip.top }}
    >
      {tooltip.text}
    </div>
  );
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [removal, setRemoval] = useState<{
    items: Material[];
    unread?: boolean;
    failure?: string;
  }>();
  const [editingId, setEditingId] = useState<string>();
  const renameInput = useRef<HTMLInputElement>(null);
  const [rename, setRename] = useState("");
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const [query, setQuery] = useState("");
  const [group, setGroup] = useState<Group>("全部");
  const [selected, setSelected] = useState(() => new Map<string, string>());
  const [revised, setRevised] = useState<string[]>([]);
  const [receiving, setReceiving] = useState(false);
  const [sort, setSort] = useState<"added" | "database">("added");
  const [provenanceId, setProvenanceId] = useState<string>();
  const [exclusionsOpen, setExclusionsOpen] = useState(false);
  const selectTab = (value: MaterialTab) => {
    setLocalTab({ value, entry });
    setTooltip(null);
  };
  const [startIndex, setStartIndex] = useState(0);
  const [pageSize, setPageSize] = useState(6);
  const pane = useRef<HTMLDivElement>(null);
  const anchor = useRef<ReturnType<typeof selectionEntry> | null>(null);
  const { id: studyId, materials, exclusions, bag } = study.server;
  const pinned = new Set(bag);
  const registered = materials.filter(
    (item) => !item.reference_only && !materialExcluded(study.server, item),
  );
  const hasMaterials = registered.length > 0;
  const counts = {
    variables: registered.length,
    literature: study.server.literature?.length ?? 0,
    files: study.server.files?.length ?? 0,
  };
  const readingFor = (item: Material) =>
    item.adoption ? readings?.get(item.adoption.digest) : undefined;
  const cardFor = (measurement: Material) =>
    cards.find(
      (card) =>
        card.id === measurement.measurement.id &&
        card.sha256 === measurement.measurement.sha256,
    );
  const productFor = (material: Material) =>
    study.server.products?.find(
      (product) =>
        product.measurement.id === material.measurement.id &&
        product.measurement.sha256 === material.measurement.sha256,
    );
  const inputNames = (product: NonNullable<ReturnType<typeof productFor>>) =>
    product.input_materials.length
      ? product.input_materials.map((item) => item.name)
      : product.input_variable_ids;
  const kindFor = (material: Material): Group =>
    productFor(material)
      ? "加工产物"
      : material.scope.kind === "society"
        ? "社会"
        : "语言";
  const databaseFor = (material: Material) =>
    cardFor(material)?.database ?? material.measurement.id.split(":")[0];
  const kinds = new Set(registered.map(kindFor));
  const ordered =
    sort === "added"
      ? registered
      : [...registered].sort(
          (left, right) =>
            naturalOrder.compare(databaseFor(left), databaseFor(right)) ||
            naturalOrder.compare(left.measurement.id, right.measurement.id),
        );
  const searchText = query.trim().toLocaleLowerCase();
  const matches = ordered.filter((measurement) => {
    if (group !== "全部" && kindFor(measurement) !== group) return false;
    if (!searchText) return true;
    const card = cardFor(measurement);
    const id = measurement.measurement.id;
    const database = databaseName(card?.database ?? id.split(":")[0]);
    const interpretation = readingFor(measurement);
    return [
      id,
      measurement.name,
      card?.name,
      `${database} ${id.split(":").pop()}`,
      materialScopeText(measurement,readingFor(measurement)),
      readingLabel(interpretation),
      interpretation?.interpretation,
      interpretation?.basis,
    ]
      .join(" ")
      .toLocaleLowerCase()
      .includes(searchText);
  });
  const materialReference = (item: Material) => ({
    kind: "material" as const,
    material_id: item.id,
    concept: study.draft.question,
    ...(item.adoption && { adoption_digest: item.adoption.digest }),
  });
  const versions = new Map(registered.map(selectionEntry));
  const isSelected = (item: Material) => selected.get(item.id) === versions.get(item.id);
  const selectedItems = registered.filter(isSelected);
  const selectedPinned = selectedItems.filter((item) => pinned.has(item.id));
  const selectedUnpinned = selectedItems.filter((item) => !pinned.has(item.id));
  const pages = Math.max(1, Math.ceil(matches.length / pageSize));
  const currentPage = Math.min(Math.floor(startIndex / pageSize), pages - 1);
  const pageItems = matches.slice(
    currentPage * pageSize,
    (currentPage + 1) * pageSize,
  );
  const hiddenSelected = selectedItems.filter(
    (item) =>
      !pageItems.some((visible) => identity(visible) === identity(item)),
  );
  const registryIdentity = JSON.stringify([...versions]);
  const managedMaterial = registered.find((item) => item.id === editingId);
  const focused = registered.find((item) => item.id === provenanceId);
  const soleSelection = selectedItems.length === 1 ? selectedItems[0] : null;
  const focusedProduct = focused && productFor(focused);
  useLayoutEffect(() => {
    if (selectedItems.length !== selected.size) {
      const changed = registered.filter((item) => selected.has(item.id) && !isSelected(item));
      if (changed.length) setRevised(changed.map((item) => item.name));
      setSelected(new Map(selectedItems.map(selectionEntry)));
    }
    if (anchor.current && versions.get(anchor.current[0]) !== anchor.current[1])
      anchor.current = null;
    if (!managedMaterial) setEditingId(undefined);
    if (!focused) setProvenanceId(undefined);
  }, [registryIdentity]);
  useLayoutEffect(() => {
    if (!focusMaterials?.length) return;
    selectTab("variables");
    setGroup("全部");
    setQuery("");
    setRevised([]);
    setSelected(new Map(registered.filter((m) => focusMaterials.includes(m.id)).map(selectionEntry)));
    const first = ordered.findIndex((m) => focusMaterials.includes(m.id));
    setStartIndex(Math.max(0, first));
    anchor.current = null;
  }, [focusMaterials]);
  useLayoutEffect(() => {
    const element = pane.current;
    if (!element || !visible || tab !== "variables") return;
    const fitRows = (height: number) => {
      if (height <= 0) return;
      const rowHeight =
        parseFloat(
          getComputedStyle(element).getPropertyValue("--material-row-height"),
        ) || 84;
      setPageSize(Math.max(1, Math.floor(height / rowHeight)));
    };
    fitRows(element.clientHeight);
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) =>
      fitRows(entry.contentRect.height),
    );
    observer.observe(element);
    return () => observer.disconnect();
  }, [visible, tab, hasMaterials]);
  useEffect(() => {
    if (pane.current) pane.current.scrollTop = 0;
    setTooltip(null);
  }, [currentPage, query, group, sort, focusMaterials]);
  const closeManagement = () => {
    setEditingId(undefined);
    setError("");
  };

  const toggle = (measurement: Material, shift: boolean) => {
    if (removal && !removal.unread) setRemoval(undefined);
    setRevised([]);
    const next = new Map(selected);
    const start = matches.findIndex((item) => item.id === anchor.current?.[0]);
    const end = matches.indexOf(measurement);
    if (shift && start >= 0 && end >= 0) {
      for (const item of matches.slice(Math.min(start, end), Math.max(start, end) + 1))
        next.set(...selectionEntry(item));
    } else if (isSelected(measurement)) {
      next.delete(measurement.id);
    } else {
      next.set(...selectionEntry(measurement));
    }
    setSelected(next);
    anchor.current = selectionEntry(measurement);
  };
  const remaining = removal?.items.filter((item) => pinned.has(item.id)) ?? [];
  const outside = removal?.items.filter((item) => !pinned.has(item.id)) ?? [];
  const restorable = outside.filter((item) =>
    registered.some((current) => current.id === item.id),
  );
  const remove = async (measurements: Material[], original = measurements) => {
    if (busy) return;
    setBusy(true);
    setError("");
    setRemoval(undefined);
    let failure: string | undefined;
    try {
      await study.flush();
      for (const measurement of measurements) {
        await workspaceApi.remove(study.server.id, measurement.id);
        setSelected((old) => {
          const next = new Map(old);
          next.delete(measurement.id);
          return next;
        });
      }
    } catch (cause) {
      failure = (cause as Error).message;
    }
    try {
      // A lost DELETE response can also mean the operation succeeded. Read
      // the shelf first, including before offering to retry or restore.
      await study.refresh();
      const stillPinned = new Set(study.snapshot().bag);
      setSelected((old) => {
        const next = new Map(old);
        for (const item of original)
          if (!stillPinned.has(item.id)) next.delete(item.id);
        return next;
      });
      setRemoval({ items: original, failure });
    } catch {
      setRemoval({ items: original, unread: true });
    } finally {
      setBusy(false);
    }
  };
  const materialAction = async (action: () => Promise<void>) => {
    setBusy(true);
    setError("");
    try {
      await study.flush();
      await action();
      await study.refresh();
      if (managedMaterial) closeManagement();
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const pin = (items: Material[]) =>
    materialAction(async () => {
      await workspaceApi.collectMaterials(studyId, items.map(identity));
      setRemoval(undefined);
    });
  const exclude = (material: Material, kind: "material" | "measurement") =>
    materialAction(async () => {
      await workspaceApi.exclude(study.server.id, {
        operation_id: operationId(),
        kind,
        id: kind === "material" ? material.id : material.measurement.id,
        reason: reasons[material.id] ?? "",
      });
    });
  const filters = () => (
    <div className="bag-filters" role="group" aria-label="变量类型">
      {groups
        .filter(
          (value) => value === "全部" || kinds.has(value) || value === group,
        )
        .map((value) => (
          <button
            key={value}
            type="button"
            aria-pressed={group === value}
            onClick={() => {
              setGroup(value);
              setStartIndex(0);
            }}
          >
            {value}
          </button>
        ))}
    </div>
  );
  const interpretationFor = (item: Material) =>
    readingLabel(readingFor(item)) ||
    (item.adoption ? "已采用，判读待核对" : "未指定判读");
  const row = (measurement: Material, index: number) => {
    const card = cardFor(measurement);
    const name = measurement.name;
    const product = productFor(measurement);
    const inspection = !product
      ? "定义"
      : product.method.kind === "code"
        ? "定义与加工依据"
        : "定义与加工前后";
    const sourceName = card?.name || name;
    const title = name === sourceName ? name : `${name} · ${sourceName}`;
    const kind = kindFor(measurement);
    const published = !product && sourceNumber(measurement.measurement.id);
    const scope = materialScopeText(measurement,readingFor(measurement));
    const interpretation = interpretationFor(measurement);
    const basis = readingFor(measurement)?.basis;
    const descriptionId = `${tabsId}-description-${index}`;
    const checked = isSelected(measurement);
    return (
      <li
        key={identity(measurement)}
        className="bag-item"
        data-material-id={measurement.id}
        draggable
        data-selected={checked || undefined}
        onDragStart={(event) => {
          const moving = checked ? selectedItems : [measurement];
          writeResearchElementsDrag(
            event.dataTransfer,
            study.server.id,
            moving.map(materialReference),
          );
        }}
      >
        <input
          type="checkbox"
          checked={checked}
          aria-label={`选择 ${name}`}
          aria-describedby={descriptionId}
          onClick={(event) => {
            event.stopPropagation();
            toggle(measurement, event.shiftKey);
          }}
          onChange={() => {}}
        />
        <button
          type="button"
          className="bag-item-label"
          aria-pressed={checked}
          aria-label={[name, kind, published].filter(Boolean).join(" ")}
          aria-describedby={
            tooltip?.text === title
              ? `${descriptionId} ${tooltipId}`
              : descriptionId
          }
          onFocus={(event) => {
            if (title.length <= 28) return;
            const rect = event.currentTarget.getBoundingClientRect();
            setTooltip({
              text: title,
              left: Math.max(8, Math.min(rect.left, window.innerWidth - 328)),
              top: Math.max(
                8,
                Math.min(rect.bottom + 4, window.innerHeight - 160),
              ),
            });
          }}
          onBlur={() => setTooltip(null)}
          onKeyDown={(event) => {
            if (event.key === "Escape" && tooltip) {
              event.stopPropagation();
              setTooltip(null);
            }
          }}
          onClick={(event) => {
            setTooltip(null);
            toggle(measurement, event.shiftKey);
          }}
        >
          <span className="bag-item-title" title={title}>
            <span className="bag-item-name">{name}</span>
            <span className="bag-item-meta">
              <span>{kind}</span>
              {published && (
                <span className="bag-item-source">{published}</span>
              )}
              {!pinned.has(measurement.id) && (
                <span className="bag-unpinned">未固定</span>
              )}
            </span>
          </span>
          <span className="bag-item-description" id={descriptionId}>
            <span className="bag-item-scope" title={scope}>
              {scope}
            </span>
            <span
              className="bag-item-reading"
              title={[interpretation, basis].filter(Boolean).join("\n")}
            >
              <span>{interpretation}</span>
              {basis && <small>{basis}</small>}
            </span>
          </span>
        </button>
        <div className="bag-row-actions">
          {card && (
            <button
              type="button"
              className="text-button"
              title={`查看${inspection}`}
              aria-label={`查看 ${name} 的${inspection}`}
              aria-describedby={descriptionId}
              onClick={() => openCard(card, measurement.id)}
            >
              <Icon name="book" size={15} />
            </button>
          )}
          {product && !card && (
            <button
              type="button"
              className="text-button"
              title="加工依据"
              aria-label={`查看 ${name} 的加工依据`}
              aria-describedby={descriptionId}
              onClick={() => setProvenanceId(measurement.id)}
            >
              <Icon name="info" size={15} />
            </button>
          )}
          {onLocate && (
            <button
              type="button"
              className="text-button"
              title="查看用途"
              aria-label={`查看 ${name} 的用途`}
              aria-describedby={descriptionId}
              onClick={() => onLocate(measurement)}
            >
              <Icon name="locate" size={16} />
            </button>
          )}
          <button
            type="button"
            className="text-button"
            title="编辑材料"
            aria-label={`编辑材料：${name}`}
            aria-describedby={descriptionId}
            onClick={(event) => {
              event.currentTarget.focus();
              setError("");
              setRename(name);
              setEditingId(measurement.id);
            }}
          >
            <Icon name="edit" size={15} />
          </button>
        </div>
      </li>
    );
  };
  const materialManagement = managedMaterial && (
    <Modal
      title={`编辑材料 · ${managedMaterial.name}`}
      layout="reading"
      className="bag-management"
      close={closeManagement}
      initialFocusRef={renameInput}
      discussionReference={materialReference(managedMaterial)}
    >
      <div
        className="bag-material-management"
        role="group"
        aria-label="材料操作"
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            event.stopPropagation();
            event.preventDefault();
            closeManagement();
          }
        }}
      >
        <dl>
          <dt>范围与类别</dt>
          <dd>{materialScopeText(managedMaterial,readingFor(managedMaterial))}</dd>
          <dt>判读</dt>
          <dd>{interpretationFor(managedMaterial)}</dd>
          {readingFor(managedMaterial)?.basis && (
            <>
              <dt>判读依据</dt>
              <dd>{readingFor(managedMaterial)?.basis}</dd>
            </>
          )}
        </dl>
        <div className="bag-material-rename">
          <label>
            材料名称
            <input
              ref={renameInput}
              value={rename}
              onChange={(event) => setRename(event.target.value)}
            />
          </label>
          <button
            type="button"
            disabled={
              busy || !rename.trim() || rename.trim() === managedMaterial.name
            }
            onClick={() =>
              void materialAction(async () => {
                await workspaceApi.renameMaterial(
                  study.server.id,
                  managedMaterial.id,
                  { operation_id: operationId(), name: rename.trim() },
                );
              })
            }
          >
            保存名称
          </button>
        </div>
        <p>排除后，相应材料将无法用于新的探索和加工。可在“已排除”中恢复。</p>
        <label>
          排除理由（可选）
          <input
            value={reasons[managedMaterial.id] ?? ""}
            onChange={(event) =>
              setReasons((old) => ({
                ...old,
                [managedMaterial.id]: event.target.value,
              }))
            }
          />
        </label>
        <div className="bag-material-exclusions">
          <button
            type="button"
            disabled={busy}
            onClick={() => void exclude(managedMaterial, "material")}
          >
            不考虑这份范围材料
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => void exclude(managedMaterial, "measurement")}
          >
            不考虑整个测量
          </button>
        </div>
        {error && (
          <p className="bag-error" role="alert">
            {error}
          </p>
        )}
      </div>
    </Modal>
  );
  const pinResult = removal && (
    <section className="bag-removal" aria-label="固定状态">
      <div role={removal.unread || remaining.length ? "alert" : "status"}>
        {removal.unread ? (
          "尚未核对固定状态，请先核对再继续。"
        ) : (
          <>
            {!!outside.length && (
              <p>
                已取消固定 {outside.length} 项
                {remaining.length > 0 &&
                  "，" + outside.map((item) => item.name).join("、")}
              </p>
            )}
            {!!remaining.length && (
              <p>
                仍固定　{remaining.map((item) => item.name).join("、")}
                {removal.failure && (
                  <small>
                    {removal.failure.includes("尚未确认")
                      ? "连接中断后已重新核对固定状态。"
                      : removal.failure}
                  </small>
                )}
              </p>
            )}
          </>
        )}
      </div>
      {removal.unread ? (
        <button
          type="button"
          disabled={busy}
          onClick={() => void remove([], removal.items)}
        >
          核对固定状态
        </button>
      ) : (
        <>
          {!!remaining.length && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void remove(remaining, removal.items)}
            >
              重试其余 {remaining.length} 项
            </button>
          )}
          {!!restorable.length && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void pin(restorable)}
            >
              重新固定 {restorable.length} 项
            </button>
          )}
          <button
            type="button"
            className="icon-button"
            aria-label="关闭固定结果"
            onClick={() => setRemoval(undefined)}
          >
            <Icon name="close" size={14} />
          </button>
        </>
      )}
    </section>
  );

  const addToCurrent = (drop?: DataTransfer) => {
    if (!onAddToExploration || busy) return;
    try {
      setError("");
      if (!drop) {
        if (selectedItems.length) onAddToExploration(selectedItems);
        return;
      }
      const value = readResearchElementsDrop(drop);
      if (!value || value.researchId !== studyId)
        throw new Error("请取用当前研究的材料。");
      onAddToExploration(droppedMaterials(value.references, registered, readings));
    } catch (cause) {
      setError((cause as Error).message);
    }
  };
  const selection = (
    <footer className="bag-selection" aria-label="所选材料操作">
      {pinResult}
      {!pinResult && revised.length > 0 && (
        <div className="bag-removal">
          <span role="status">
            “{revised[0]}”{revised.length > 1 && `等 ${revised.length} 项`}的材料版本已更新，已取消勾选。请核对后再选。
          </span>
          <button type="button" className="icon-button" aria-label="关闭材料更新提示" onClick={() => setRevised([])}>
            <Icon name="close" size={14} />
          </button>
        </div>
      )}
      {selectedItems.length > 0 ? (
        <>
          <div className="bag-selection-summary">
            <span aria-live="polite">已选 {selectedItems.length}</span>
            {hiddenSelected.length > 0 && (
              <details className="bag-hidden-selection">
                <summary>含 {hiddenSelected.length} 项未显示</summary>
                <ul aria-label="未显示的所选材料">
                  {hiddenSelected.map((item) => (
                    <li key={item.id}>
                      <strong>{item.name}</strong>
                      <span>
                        {materialScopeText(item,readingFor(item))}， {interpretationFor(item)}
                      </span>
                    </li>
                  ))}
                </ul>
              </details>
            )}
            <button
              type="button"
              className="text-button"
              onClick={() => {
                setSelected(new Map());
                setRevised([]);
                anchor.current = null;
              }}
            >
              清除选择
            </button>
          </div>
          <div className="bag-next">
            {selectedPinned.length > 0 && !removal && (
              <button
                type="button"
                className="text-button"
                aria-label={`不再固定（${selectedPinned.length}）`}
                title="取消固定后仍可在全部材料中使用"
                disabled={busy}
                onClick={() => void remove(selectedPinned)}
              >
                不再固定
                {selectedUnpinned.length > 0 && ` ${selectedPinned.length} 项`}
              </button>
            )}
            {selectedUnpinned.length > 0 && (
              <button
                type="button"
                className="text-button"
                aria-label={`固定所选（${selectedUnpinned.length}）`}
                disabled={busy || !!removal?.unread}
                onClick={() => void pin(selectedUnpinned)}
              >
                固定
                {selectedPinned.length > 0
                  ? ` ${selectedUnpinned.length} 项`
                  : "所选"}
              </button>
            )}
            <CiteSelection
              researchId={studyId}
              reference={materialReference(selectedItems[0])}
              contextReferences={selectedItems.slice(1).map(materialReference)}
            />
            {onProcess && (
              <button
                type="button"
                onClick={() => onProcess(selectedItems.map(identity))}
              >
                加工与范围
              </button>
            )}
            {onExplore && (
              <button
                type="button"
                className="primary"
                aria-label={
                  soleSelection ? `探索分布：${soleSelection.name}` : undefined
                }
                onClick={() => onExplore(selectedItems.map(identity))}
              >
                {soleSelection ? "探索分布" : "探索共同分布"}
              </button>
            )}
          </div>
        </>
      ) : (
        !removal && (
          <span className="bag-selection-hint">
            {onAddToExploration
              ? "勾选变量，或将变量拖到“加入当前探索”。"
              : "勾选变量后可一起探索、加工或引用。"}
            按住 Shift 可连续选择。
          </span>
        )
      )}
      {onAddToExploration && (
        <button
          type="button"
          className="bag-add-here"
          disabled={busy}
          aria-disabled={!selectedItems.length || busy}
          data-receiving={receiving || undefined}
          onClick={() => addToCurrent()}
          onDragOver={allowResearchAttachmentDrop}
          onDragEnter={(event) => setReceiving(hasResearchElementDrag(event.dataTransfer))}
          onDragLeave={() => setReceiving(false)}
          onDrop={(event) => {
            setReceiving(false);
            if (!hasResearchElementDrag(event.dataTransfer)) return;
            event.preventDefault();
            event.stopPropagation();
            addToCurrent(event.dataTransfer);
          }}
        >
          加入当前探索
        </button>
      )}
    </footer>
  );
  const openDiscovery = (
    <button type="button" className="primary bag-discover" onClick={discover}>
      <Icon name="plus" size={16} />
      查找变量
    </button>
  );
  const variables = (
    <>
      <div className="bag-variables-tools">
        <div className="bag-search-field">
          <Icon name="search" size={16} />
          <input
            type="search"
            className="bag-search-input"
            aria-label="查找本研究变量"
            placeholder="查找名称、编号、范围或判读"
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setStartIndex(0);
            }}
          />
        </div>
        {(kinds.size > 1 || group !== "全部") && filters()}
        <label className="bag-sort">
          <Icon name="sort" size={16} />
          <select
            aria-label="材料排序"
            value={sort}
            onChange={(event) => {
              setSort(event.target.value as "added" | "database");
              setStartIndex(0);
            }}
          >
            <option value="added">添加顺序</option>
            <option value="database">数据库 / 编号</option>
          </select>
        </label>
      </div>
      <div className="bag-headings">
        <span>
          变量与来源
          {matches.length !== registered.length && ` · ${matches.length} 项`}
        </span>
        <span>范围与类别</span>
        <span>采用的判读</span>
        {pages > 1 && (
          <nav className="bag-pagination" aria-label="变量分页">
            <button
              type="button"
              aria-label="变量上一页"
              disabled={!currentPage}
              onClick={() => setStartIndex((currentPage - 1) * pageSize)}
            >
              <Icon name="chevron-left" size={16} />
            </button>
            <span>
              {currentPage + 1} / {pages}
            </span>
            <button
              type="button"
              aria-label="变量下一页"
              disabled={currentPage + 1 >= pages}
              onClick={() => setStartIndex((currentPage + 1) * pageSize)}
            >
              <Icon name="chevron-right" size={16} />
            </button>
          </nav>
        )}
      </div>
      <div
        className="bag-list-pane"
        ref={pane}
        onScroll={() => setTooltip(null)}
      >
        <ul className="bag-items">{pageItems.map(row)}</ul>
        {!matches.length && (
          <div className="bag-empty">
            <p>没有匹配的变量</p>
            <button
              type="button"
              onClick={() => {
                setQuery("");
                setGroup("全部");
                setStartIndex(0);
              }}
            >
              显示全部变量
            </button>
          </div>
        )}
      </div>
      {selection}
    </>
  );

  return (
    <>
      <Container
        className="variable-bag"
        aria-label={embedded ? undefined : "全部材料"}
        hidden={!visible}
      >
        <div className="bag-browser-header">
          <div
            className="bag-material-tabs"
            role="tablist"
            aria-label="材料类型"
          >
            {materialTabs.map((value, index) => (
              <button
                key={value}
                id={`${tabsId}-${value}`}
                type="button"
                role="tab"
                aria-selected={tab === value}
                aria-controls={`${tabsId}-${value}-panel`}
                tabIndex={tab === value ? 0 : -1}
                onClick={() => selectTab(value)}
                onKeyDown={(event) => {
                  const next =
                    event.key === "Home"
                      ? 0
                      : event.key === "End"
                        ? materialTabs.length - 1
                        : event.key === "ArrowLeft" ||
                            event.key === "ArrowRight"
                          ? (index +
                              (event.key === "ArrowRight"
                                ? 1
                                : materialTabs.length - 1)) %
                            materialTabs.length
                          : null;
                  if (next === null) return;
                  event.preventDefault();
                  const nextTab = materialTabs[next];
                  selectTab(nextTab);
                  document.getElementById(`${tabsId}-${nextTab}`)?.focus();
                }}
              >
                {tabLabels[value]}{" "}
                {value !== "readings" && value !== "tables" && <span>{counts[value]}</span>}
              </button>
            ))}
          </div>

          {tab === "variables" && (
            <>
              {exclusions.length > 0 && (
                <button
                  type="button"
                  className="text-button bag-exclusions"
                  onClick={() => {
                    setError("");
                    setExclusionsOpen(true);
                  }}
                >
                  已排除 <span>{exclusions.length}</span>
                </button>
              )}
              {hasMaterials && openDiscovery}
            </>
          )}
        </div>
        <MaterialPanel
          id={`${tabsId}-tables`}
          active={visible && tab === "tables"}
        >
          {tableActions && <TableBrowser actions={tableActions} active={visible && tab === "tables"} />}
        </MaterialPanel>
        <MaterialPanel
          id={`${tabsId}-readings`}
          active={visible && tab === "readings"}
        >
          <Readings
            research={studyId}
            select={setReading}
            refresh={study.server.version}
          />
          {reading && visible && tab === "readings" && (
            <EvidenceReader
              research={studyId}
              target={reading}
              close={() => setReading(undefined)}
            />
          )}
        </MaterialPanel>
        <MaterialPanel
          id={`${tabsId}-files`}
          active={visible && tab === "files"}
        >
          <FileShelf study={study} />
        </MaterialPanel>
        <MaterialPanel
          id={`${tabsId}-literature`}
          active={visible && tab === "literature"}
        >
          <LiteratureShelf study={study} openSource={openSource} />
        </MaterialPanel>
        <MaterialPanel
          id={`${tabsId}-variables`}
          active={visible && tab === "variables"}
        >
          {hasMaterials ? (
            variables
          ) : (
            <div className="bag-list-pane bag-empty-shelf">
              <svg
                className="bag-empty-illustration"
                viewBox="0 0 128 80"
                aria-hidden="true"
                focusable="false"
              >
                <path d="M13 66h102" stroke="var(--color-decoration-line)" />
                <rect
                  x="43"
                  y="11"
                  width="60"
                  height="46"
                  rx="3"
                  transform="rotate(9 43 11)"
                  fill="var(--color-selected-surface)"
                  stroke="var(--color-decoration-line)"
                />
                <rect
                  x="25"
                  y="17"
                  width="66"
                  height="46"
                  rx="3"
                  transform="rotate(-7 25 17)"
                  fill="var(--color-surface)"
                  stroke="var(--color-decoration-line)"
                />
                <path
                  d="M35 25l46-6m-45 16 46-6M37 45l46-6M39 55l46-6M48 23l4 30m7-31 4 30m7-31 4 30"
                  fill="none"
                  stroke="var(--color-border)"
                />
                <path
                  d="M38 45c11 1 12-14 22-13 8 1 10 7 18 3"
                  fill="none"
                  stroke="var(--color-primary)"
                  strokeLinecap="round"
                />
                <circle
                  cx="60"
                  cy="32"
                  r="2.7"
                  fill="var(--color-decoration-line)"
                />
              </svg>

              <p>暂无变量</p>
              <span>
                先查找变量并核对定义。选中多份材料后，可以一起探索它们的分布。
              </span>
              {openDiscovery}
            </div>
          )}
          {!exclusionsOpen && !managedMaterial && error && (
            <p className="bag-error" role="alert">
              {error}
            </p>
          )}
          {tooltipView}
        </MaterialPanel>
      </Container>
      {visible && tab === "variables" && materialManagement}
      {visible && tab === "variables" && exclusionsOpen && (
        <Modal
          title="已排除"
          layout="reading"
          className="bag-management"
          close={() => {
            setExclusionsOpen(false);
            setError("");
          }}
        >
          <ul className="bag-removed">
            {exclusions.map((item) => {
              const material =
                item.kind === "material"
                  ? materials.find((m) => m.id === item.id)
                  : undefined;
              const name =
                item.kind === "material"
                  ? material?.name
                  : cards.find((card) => card.id === item.id)?.name;
              const code = sourceNumber(material?.measurement.id ?? item.id);
              return (
                <li key={`${item.kind}:${item.id}`}>
                  <div>
                    <strong>
                      {name ??
                        code ??
                        (item.kind === "material"
                          ? "未命名材料"
                          : "未命名测量")}
                    </strong>
                    <span>
                      {item.kind === "material" ? "范围材料" : "整个测量"}
                      {name && code && ` · ${code}`}
                    </span>
                    {material && (
                      <p>
                        {materialScopeText(material,readingFor(material))}，{" "}
                        {interpretationFor(material)}
                      </p>
                    )}
                    {item.reason && <p>{item.reason}</p>}
                  </div>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() =>
                      void materialAction(async () => {
                        await workspaceApi.restoreExclusion(
                          studyId,
                          item.kind,
                          item.id,
                          operationId(),
                        );
                      })
                    }
                  >
                    解除排除
                  </button>
                </li>
              );
            })}
          </ul>
          {!exclusions.length && <p className="bag-empty">暂无排除记录</p>}
          {error && (
            <p className="bag-error" role="alert">
              {error}
            </p>
          )}
        </Modal>
      )}
      {visible && tab === "variables" && focused && focusedProduct && (
        <Modal
          title={`${focused.name} · 加工依据`}
          discussionReference={materialReference(focused)}
          layout="reading"
          close={() => setProvenanceId(undefined)}
        >
          <TransformProvenance
            product={focusedProduct}
            research={studyId}
            inputNames={inputNames(focusedProduct)}
          />
        </Modal>
      )}
    </>
  );
}
