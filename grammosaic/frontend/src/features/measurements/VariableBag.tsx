import { bagMaterials, databaseName, materialLimits, sourceNumber } from "../../shared/materials";
import { operationId } from "../../shared/api/client";
import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type FocusEvent,
  type MouseEvent,
} from "react";
import type { CardRef } from "../../shared/contracts";
import type { Study } from "../../shared/study";
import { workspaceApi, type Material } from "../../shared/api/workspace";
import { Icon } from "../../shared/Icon";
import { Modal } from "../../shared/Modal";
import { CiteSelection, writeResearchElementsDrag } from "../../shared/ResearchElement";
import { FileShelf } from "../files/FileShelf";
import { Readings } from "../knowledge/Readings";
import { EvidenceReader, type Location } from "../evidence/EvidenceReader";
import { LiteratureShelf } from "../sources/LiteratureShelf";
import { TransformProvenance } from "../analysis/TransformEditor";
import "./VariableBag.css";

const scopeLabel = (scope: Material["scope"]) => {
  const include =
    scope.kind === "language" ? scope.family_roots : scope.society_areas;
  const exclude =
    scope.kind === "language"
      ? scope.excluded_family_roots
      : scope.excluded_society_areas;
  return `${scope.kind === "language" ? "谱系" : "Area"}：${include == null ? "全部" : include.length ? include.join("、") : "空范围"}${exclude?.length ? `；排除 ${exclude.join("、")}` : ""}`;
};

const groups = ["全部", "语言", "社会", "加工产物"] as const;
type Group = (typeof groups)[number];
const materialTabs = ["variables", "literature", "files", "readings"] as const;
type MaterialTab = (typeof materialTabs)[number];
const identity = (measurement: Material) => measurement.id;
const naturalOrder = new Intl.Collator("en", {
  numeric: true,
  sensitivity: "base",
});

export function VariableBag({
  study,
  cards,
  openCard,
  onExplore,
  onProcess,
  discover,
  focusMaterials,
  openSource,
  embedded = false,
}: {
  study: Study;
  cards: CardRef[];
  openCard: (card: CardRef, materialId: string) => void;
  onExplore?: (materialIds: string[]) => void;
  onProcess?: (materialIds: string[]) => void;
  discover: () => void;
  focusMaterials?: string[];
  openSource?: (source: { document_id: string; release: string }) => void;
  embedded?: boolean;
}) {
  const Container = embedded ? "div" : "aside";
  const [tab, setTab] = useState<MaterialTab>("variables");
  const [reading, setReading] = useState<Location>();
  const tabsId = useId();
  const tooltipId = useId();
  const [tooltip, setTooltip] = useState<{
    text: string;
    left: number;
    top: number;
  } | null>(null);
  const tooltipProps = (text: string) => {
    const show = (event: MouseEvent<HTMLElement> | FocusEvent<HTMLElement>) => {
      const rect = event.currentTarget.getBoundingClientRect();
      setTooltip({
        text,
        left: Math.max(8, Math.min(rect.left, window.innerWidth - 328)),
        top: Math.max(8, Math.min(rect.bottom + 4, window.innerHeight - 160)),
      });
    };
    return {
      onMouseEnter: show,
      onMouseLeave: () => setTooltip(null),
      onFocus: show,
      onBlur: () => setTooltip(null),
      "aria-describedby": tooltip?.text === text ? tooltipId : undefined,
    };
  };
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
  const [managedMaterial, setManagedMaterial] = useState<Material | null>(null);
  const managementId = useId();
  const manageTrigger = useRef<HTMLButtonElement>(null);
  const renameInput = useRef<HTMLInputElement>(null);
  const [rename, setRename] = useState("");
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const [query, setQuery] = useState("");
  const [group, setGroup] = useState<Group>("全部");
  const [selected, setSelected] = useState<string[]>([]);
  const [focusedId, setFocusedId] = useState<string | null>(null);
  const [sort, setSort] = useState<"added" | "database">("added");
  const [provenanceOpen, setProvenanceOpen] = useState(false);
  const [manager, setManager] = useState<"removed" | "saved" | null>(null);
  const selectTab = (value: MaterialTab) => {
    setTab(value);
    setTooltip(null);
    if (value !== "variables") setManagedMaterial(null);
  };
  const [page, setPage] = useState(0);
  const [pageSize, setPageSize] = useState(6);
  const pane = useRef<HTMLDivElement>(null);
  const previousStudyId = useRef<string | null>(null);
  const anchor = useRef<string | null>(null);
  const bag = bagMaterials(study.server);
  const hasMaterials = bag.length > 0;
  const savedOutside = study.server.materials.filter(
    (item) => !study.server.bag.includes(item.id),
  );
  const canManage =
    study.server.exclusions.length > 0 || savedOutside.length > 0;
  const isExcluded = (item: Material) =>
    study.server.exclusions.some((exclusion) =>
      exclusion.kind === "material"
        ? exclusion.id === item.id
        : exclusion.id === item.measurement.id,
    );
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
  const kinds = new Set(bag.map(kindFor));
  const ordered =
    sort === "added"
      ? bag
      : [...bag].sort(
          (left, right) =>
            naturalOrder.compare(databaseFor(left), databaseFor(right)) ||
            naturalOrder.compare(left.measurement.id, right.measurement.id),
        );
  const searchText = query.trim().toLocaleLowerCase();
  const visible = ordered.filter((measurement) => {
    if (group !== "全部" && kindFor(measurement) !== group) return false;
    if (!searchText) return true;
    const card = cardFor(measurement);
    const id = measurement.measurement.id;
    const database = databaseName(card?.database ?? id.split(":")[0]);
    return [id, measurement.name, card?.name, `${database} ${id.split(":").pop()}`]
      .join(" ")
      .toLocaleLowerCase()
      .includes(searchText);
  });
  const materialReference = (item: Material) => ({
    kind: "material" as const, material_id: item.id, concept: study.draft.question,
  });
  const selectedItems = bag.filter((measurement) =>
    selected.includes(identity(measurement)),
  );
  useEffect(() => {
    if (!focusMaterials?.length) return;
    setTab("variables");
    setGroup("全部");
    setQuery("");
    setSelected(focusMaterials);
    const first = ordered.findIndex(m => focusMaterials.includes(m.id));
    setPage(Math.max(0, Math.floor(first / pageSize)));
  }, [focusMaterials]);
  const pages = Math.max(1, Math.ceil(visible.length / pageSize));
  const currentPage = Math.min(page, pages - 1);
  const pageItems = visible.slice(
    currentPage * pageSize,
    (currentPage + 1) * pageSize,
  );
  const hiddenSelected = selectedItems.filter(
    (item) =>
      !pageItems.some((visible) => identity(visible) === identity(item)),
  );
  const bagIdentity = JSON.stringify(study.server.bag);
  const studyId = study.server.id;
  const focused = bag.find((item) => item.id === focusedId);
  const soleSelection = selectedItems.length === 1 ? selectedItems[0] : null;
  const focusedProduct = focused && productFor(focused);
  useLayoutEffect(() => {
    const previous = previousStudyId.current;
    const ids = new Set(study.server.bag);
    previousStudyId.current = studyId;
    if (previous !== studyId) {
      setSelected([]);
      setRemoval(undefined);
      setFocusedId(null);
      setManagedMaterial(null);
      setProvenanceOpen(false);
      anchor.current = null;
      return;
    }
    setSelected((old) => old.filter((key) => ids.has(key)));
    if (focusedId && !ids.has(focusedId)) {
      setFocusedId(null);
      setProvenanceOpen(false);
      setManagedMaterial(null);
    }
  }, [bagIdentity, studyId]);
  useEffect(() => {
    const element = pane.current;
    if (!element || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.height > 0)
        // Measure the whole page: selecting a row must not change the page boundaries.
        setPageSize(Math.max(1, Math.floor(entry.contentRect.height / 60)));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [tab, hasMaterials]);
  useEffect(() => {
    if (managedMaterial) renameInput.current?.focus();
  }, [managedMaterial]);
  const closeManagement = () => {
    setManagedMaterial(null);
    manageTrigger.current?.focus();
  };

  const toggle = (measurement: Material, shift: boolean) => {
    const key = identity(measurement);
    setFocusedId(key);
    setManagedMaterial(null);
    const start = visible.findIndex(
      (item) => identity(item) === anchor.current,
    );
    const end = visible.findIndex((item) => identity(item) === key);
    if (shift && start >= 0 && end >= 0) {
      const keys = visible
        .slice(Math.min(start, end), Math.max(start, end) + 1)
        .map(identity);
      setSelected((old) => [...new Set([...old, ...keys])]);
    } else {
      setSelected((old) =>
        old.includes(key)
          ? old.filter((value) => value !== key)
          : [...old, key],
      );
    }
    anchor.current = key;
  };
  const remaining = removal?.items.filter(item => study.server.bag.includes(item.id)) ?? [];
  const outside = removal?.items.filter(item => !study.server.bag.includes(item.id)) ?? [];
  const restorable = outside.filter(item => savedOutside.some(current =>
    current.id === item.id && !isExcluded(current)));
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
        setSelected((old) => old.filter((value) => value !== identity(measurement)));
      }
    } catch (cause) {
      failure = (cause as Error).message;
    }
    try {
      // A lost DELETE response can also mean the operation succeeded. Read
      // the shelf first, including before offering to retry or restore.
      await study.refresh();
      if (managedMaterial && !failure) closeManagement();
      if (managedMaterial && failure && study.snapshot().bag.includes(managedMaterial.id)) setError(failure);
      else setRemoval({items: original, failure});
    } catch {
      setRemoval({items: original, unread: true});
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
              setPage(0);
            }}
          >
            {value}
          </button>
        ))}
    </div>
  );
  const search = (className?: string) => (
    <input
      type="search"
      className={className}
      aria-label="查找材料架变量"
      placeholder="查找变量或代码"
      value={query}
      onChange={(event) => {
        setQuery(event.target.value);
        setPage(0);
      }}
    />
  );
  const row = (measurement: Material) => {
    const card = cardFor(measurement);
    const name = measurement.name;
    const product = productFor(measurement);
    const inspection = !product ? "定义" : product.method.kind === "code" ? "定义与加工依据" : "定义与加工前后";
    const sourceName = card?.name || name;
    const title = name === sourceName ? name : `${name} · ${sourceName}`;
    const kind = kindFor(measurement);
    const published = !product && sourceNumber(measurement.measurement.id);
    const limits = materialLimits(measurement);
    const checked = selected.includes(identity(measurement));
    return (
      <li
        key={identity(measurement)}
        className="bag-item"
        data-material-id={measurement.id}
        draggable
        data-selected={checked || undefined}
        data-focused={focusedId === measurement.id || undefined}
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
          {...tooltipProps(title)}
          onClick={(event) => toggle(measurement, event.shiftKey)}
        >
          <span className="bag-item-name">{name}</span>
          <span className="bag-item-meta">
            <span className="bag-item-kind">{kind}</span>
            {published && <span className="bag-item-source">{published}</span>}
            {limits && <span>{limits}</span>}
          </span>
        </button>
        <div className="bag-row-actions">
          {card && (
            <button
              type="button"
              className="text-button"
              title={`查看${inspection}`}
              aria-label={`查看 ${name} 的${inspection}`}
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
              onClick={() => {
                setFocusedId(measurement.id);
                setProvenanceOpen(true);
              }}
            >
              <Icon name="info" size={15} />
            </button>
          )}
          <button
            type="button"
            className="text-button"
            title="编辑材料"
            aria-label={`编辑材料：${name}`}
            onClick={(event) => {
              manageTrigger.current = event.currentTarget;
              setRename(name);
              setManagedMaterial(measurement);
            }}
          >
            <Icon name="edit" size={15} />
          </button>
        </div>
      </li>
    );
  };
  const materialManagement = managedMaterial && (
    <div
      id={managementId}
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
      <header>
        <strong>编辑 · {managedMaterial.name}</strong>
        <button type="button" className="text-button" onClick={closeManagement}>
          关闭
        </button>
      </header>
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
          disabled={busy || !rename.trim()}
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
  );
  return (
    <>
      <Container
        className="variable-bag"
        aria-label={embedded ? undefined : "材料架"}
      >
        {!embedded && <header>材料架</header>}
        <>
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
                {value === "variables"
                  ? `变量 · ${bag.length}`
                  : value === "literature"
                    ? `文献 · ${study.server.literature?.length ?? 0}`
                    : value === "readings" ? "笔记" : `文件 · ${study.server.files?.length ?? 0}`}
              </button>
            ))}
          </div>
          <div className="bag-tab-content" id={`${tabsId}-readings-panel`} role="tabpanel"
            aria-labelledby={`${tabsId}-readings`} hidden={tab !== "readings"}>
            {tab === "readings" && <Readings research={studyId} select={setReading} refresh={study.server.version}/>}
            {reading && <EvidenceReader research={studyId} target={reading} close={() => setReading(undefined)}/>}
          </div>
          <div
            className="bag-tab-content"
            id={`${tabsId}-files-panel`}
            role="tabpanel"
            aria-labelledby={`${tabsId}-files`}
            hidden={tab !== "files"}
          >
            <FileShelf study={study} />
          </div>
          <div
            className="bag-tab-content"
            id={`${tabsId}-literature-panel`}
            role="tabpanel"
            aria-labelledby={`${tabsId}-literature`}
            hidden={tab !== "literature"}
          >
            <LiteratureShelf study={study} openSource={openSource} />
          </div>
          <div
            className="bag-tab-content"
            id={`${tabsId}-variables-panel`}
            role="tabpanel"
            aria-labelledby={`${tabsId}-variables`}
            hidden={tab !== "variables"}
          >
            {hasMaterials ? (
              <>
                <div className="bag-search-add">
                  <div className="bag-search-field">
                    <Icon name="search" size={15} />
                    {search("bag-search-input")}
                  </div>
                  <label
                    className="bag-sort"
                    data-sorted={sort === "database" || undefined}
                    title={
                      sort === "added"
                        ? "材料排序 · 添加顺序"
                        : "材料排序 · 数据库 / 编号"
                    }
                  >
                    <Icon name="sort" size={16} />
                    <select
                      aria-label="材料排序"
                      value={sort}
                      onChange={(event) => {
                        setSort(event.target.value as "added" | "database");
                        setPage(0);
                      }}
                    >
                      <option value="added">添加顺序</option>
                      <option value="database">数据库 / 编号</option>
                    </select>
                  </label>
                  <button
                    type="button"
                    aria-label="寻找与添加变量"
                    {...tooltipProps("寻找与添加变量")}
                    onClick={discover}
                  >
                    <Icon name="plus" size={18} />
                  </button>
                </div>
                {(kinds.size > 1 || group !== "全部") && filters()}
                <div className="bag-page" ref={pane}>
                  <div className="bag-list-pane">
                    <ul className="bag-items">{pageItems.map(row)}</ul>
                    {!visible.length && (
                      <div className="bag-empty">
                        <p>没有匹配的变量</p>
                        <button type="button" onClick={() => { setQuery(""); setGroup("全部"); setPage(0); }}>
                          显示全部变量
                        </button>
                      </div>
                    )}
                  </div>
                  {selectedItems.length > 0 && (
                    <footer className="bag-selection" aria-label="所选材料操作">
                      <div className="bag-selection-summary">
                        <span aria-live="polite">
                          已选 {selectedItems.length}
                        </span>
                        <button
                          type="button"
                          className="text-button"
                          onClick={() => setSelected([])}
                        >
                          清除选择
                        </button>
                        <button
                          type="button"
                          className="text-button bag-remove"
                          aria-label={`移出材料架（${selectedItems.length}）`}
                          title="从材料架移除所选材料"
                          disabled={busy || !!removal?.unread}
                          onClick={() => void remove(selectedItems)}
                        >
                          移出材料架
                        </button>
                      </div>
                      {hiddenSelected.length > 0 && (
                        <details className="bag-hidden-selection">
                          <summary>含 {hiddenSelected.length} 项未显示</summary>
                          <ul aria-label="未显示的所选材料">
                            {hiddenSelected.map((item) => (
                              <li key={item.id}>{item.name}</li>
                            ))}
                          </ul>
                        </details>
                      )}
                      <div className="bag-next">
                        <CiteSelection researchId={study.server.id} reference={materialReference(selectedItems[0])}
                          contextReferences={selectedItems.slice(1).map(materialReference)} />
                        {onExplore && (
                          <button
                            type="button"
                            className="primary"
                            aria-label={
                              soleSelection
                                ? `探索分布：${soleSelection.name}`
                                : undefined
                            }
                            onClick={() => onExplore(selectedItems.map(identity))}
                          >
                            {soleSelection ? "探索分布" : "探索共同分布"}
                          </button>
                        )}
                        {onProcess && (
                          <button
                            type="button"
                            onClick={() => onProcess(selectedItems.map(identity))}
                          >
                            加工
                          </button>
                        )}
                      </div>
                    </footer>
                  )}
                </div>
                {pages > 1 && (
                  <nav className="bag-pagination" aria-label="材料架分页">
                    <button
                      type="button"
                      aria-label="材料架上一页"
                      disabled={!currentPage}
                      onClick={() => setPage(currentPage - 1)}
                    >
                      <Icon name="chevron-left" size={16} />
                    </button>
                    <span>
                      {currentPage + 1} / {pages}
                      {visible.length !== bag.length &&
                        ` · ${visible.length} 项`}
                    </span>
                    <button
                      type="button"
                      aria-label="材料架下一页"
                      disabled={currentPage + 1 >= pages}
                      onClick={() => setPage(currentPage + 1)}
                    >
                      <Icon name="chevron-right" size={16} />
                    </button>
                  </nav>
                )}
              </>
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
                  <circle cx="60" cy="32" r="2.7" fill="var(--color-decoration-line)" />
                </svg>
                <p>暂无变量</p>
                <span>查找后可核对原定义。选中两项或更多变量，即可查看共同分布。</span>
                <button
                  type="button"
                  className="bag-discover"
                  onClick={discover}
                >
                  <Icon name="search" size={16} />
                  查找材料
                </button>
              </div>
            )}
            {removal && !manager && !managedMaterial && (
              <section className="bag-removal" aria-label="移出结果">
                <div role={removal.unread || remaining.length ? "alert" : "status"}>
                  {removal.unread ? "尚未核对材料架，已暂停移出。" : (
                    <>
                      {!!outside.length && <p>已移出 {outside.length} 项
                        {remaining.length > 0 && "，" + outside.map(item => item.name).join("、")}</p>}
                      {!!remaining.length && <p>还在架上　{remaining.map(item => item.name).join("、")}
                        {removal.failure && <small>{removal.failure.includes("尚未确认")
                          ? "连接中断后已重新核对材料架。" : removal.failure}</small>}</p>}
                    </>
                  )}
                </div>
                {removal.unread ? (
                  <button type="button" disabled={busy} onClick={() => void remove([], removal.items)}>核对材料架</button>
                ) : <>
                  {!!remaining.length && <button type="button" disabled={busy}
                    onClick={() => void remove(remaining, removal.items)}>重试其余 {remaining.length} 项</button>}
                  {!!restorable.length && <button type="button" disabled={busy}
                    onClick={() => void materialAction(async () => {
                      await workspaceApi.collectMaterials(study.server.id, restorable.map(item => item.id));
                      setRemoval(undefined);
                    })}>放回已移出的 {restorable.length} 项</button>}
                  <button type="button" className="icon-button" aria-label="关闭移出结果"
                    onClick={() => setRemoval(undefined)}><Icon name="close" size={14} /></button>
                </>}
              </section>
            )}
            {canManage && (
              <button
                type="button"
                className="bag-manage"
                onClick={() => {
                  setManagedMaterial(null);
                  setManager(savedOutside.length ? "saved" : "removed");
                  setTooltip(null);
                }}
              >
                <Icon name="settings" size={16} />
                架外材料
                {study.server.exclusions.length > 0 &&
                  ` · 已排除 ${study.server.exclusions.length}`}
              </button>
            )}
          </div>
          {tooltipView}
          {!manager && materialManagement}
          {!manager && !managedMaterial && error && (
            <p className="bag-error" role="alert">
              {error}
            </p>
          )}
        </>
      </Container>
      {manager && (
        <Modal
          title="架外材料"
          discussionReference={
            focused
              ? {
                  kind: "material",
                  material_id: focused.id,
                  concept: study.draft.question,
                }
              : undefined
          }
          layout="reading"
          className="bag-management"
          close={() => {
            setManager(null);
            setManagedMaterial(null);
          }}
        >
          <div className="bag-manager-toolbar">
            <div role="group" aria-label="材料架管理内容">
              <button
                type="button"
                aria-pressed={manager === "removed"}
                onClick={() => {
                  setManager("removed");
                  setManagedMaterial(null);
                }}
              >
                已排除 · {study.server.exclusions.length}
              </button>
              <button
                type="button"
                aria-pressed={manager === "saved"}
                onClick={() => {
                  setManager("saved");
                  setManagedMaterial(null);
                }}
              >
                架外已保存 · {savedOutside.length}
              </button>
            </div>
          </div>
          <div className="bag-manager-list" onScroll={() => setTooltip(null)}>
            {manager === "saved" ? (
              <ul className="bag-removed">
                {savedOutside.map((item) => (
                  <li key={item.id}>
                    <strong>{item.name}</strong>
                    <span>{scopeLabel(item.scope)}</span>
                    {isExcluded(item) ? (
                      <span className="bag-item-kind">已排除</span>
                    ) : (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          void materialAction(async () => {
                            await workspaceApi.collectMaterials(
                              study.server.id,
                              [item.id],
                            );
                          })
                        }
                      >
                        放回材料架
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <ul className="bag-removed">
                {study.server.exclusions.map((item) => (
                  <li key={`${item.kind}:${item.id}`}>
                    <strong>
                      {item.kind === "material"
                        ? (study.server.materials.find(
                            (value) => value.id === item.id,
                          )?.name ?? item.id)
                        : (cards.find((card) => card.id === item.id)?.name ??
                          item.id)}
                    </strong>
                    <span>
                      {item.kind === "material" ? "范围材料" : "整个测量"}
                    </span>
                    <code>{item.id}</code>
                    {item.reason && <p>{item.reason}</p>}
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void materialAction(async () => {
                          await workspaceApi.restoreExclusion(
                            study.server.id,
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
                ))}
              </ul>
            )}
          </div>
          {tooltipView}
          {materialManagement}
          {!managedMaterial && error && (
            <p className="bag-error" role="alert">
              {error}
            </p>
          )}
        </Modal>
      )}
      {provenanceOpen && focusedProduct && (
        <Modal
          title={`${focused?.name} · 加工依据`}
          discussionReference={
            focused
              ? {
                  kind: "material",
                  material_id: focused.id,
                  concept: study.draft.question,
                }
              : undefined
          }
          layout="reading"
          close={() => setProvenanceOpen(false)}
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
