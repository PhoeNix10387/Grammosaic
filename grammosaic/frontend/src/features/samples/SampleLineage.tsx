import type { ClassificationForestModel } from "./ClassificationForest";
import type { ClassificationColorSegment } from "./ClassificationCrowns";

// Walk the supplied parent edges exactly. Record associations (even on internal
// nodes) are shown under the name, never drawn as extra taxonomy edges.
export function SampleLineage({
  model,
  selected,
  segments,
  close,
}: {
  model: ClassificationForestModel;
  selected: Set<string>;
  segments?: ReadonlyMap<string, readonly ClassificationColorSegment[]>;
  close: () => void;
}) {
  const roots = new Set<string>();
  const included = new Set<string>();
  const missing: string[] = [];
  for (const id of selected) {
    const item = model.languages.get(id);
    if (!item?.node_id) {
      missing.push(item?.name || id);
      continue;
    }
    let current = item.node_id;
    while (!included.has(current)) {
      included.add(current);
      const parent = model.parents.get(current);
      if (!parent) {
        roots.add(current);
        break;
      }
      current = parent;
    }
  }
  function branch(id: string) {
    const node = model.nodes.get(id)!;
    const children = (model.children.get(id) ?? []).filter((child) => included.has(child));
    const records = model.associated.get(id)?.filter((record) => selected.has(record.language_id));
    return (
      <li key={id} data-node-id={id} data-parent-id={model.parents.get(id)}>
        {node.parent_id && !model.parents.has(id) && <small>上级缺失</small>}
        <span className="sample-lineage-node">
          {node.name || node.glottocode}
          {node.name && <small>{node.glottocode}</small>}
        </span>
        {records?.map((item) => {
          const colors = segments?.get(item.language_id);
          return (
            <span
              className="sample-lineage-language"
              key={item.language_id}
              data-language-id={item.language_id}
              tabIndex={0}
              title={colors?.map((color) => color.label).join(" / ")}
            >
              {colors?.map((segment) => (
                <i key={segment.label} style={{ background: segment.color }} />
              ))}
              {item.name || item.language_id}
            </span>
          );
        })}
        {!!children.length && <ul>{children.map(branch)}</ul>}
      </li>
    );
  }
  return (
    <section
      className="sample-lineage"
      aria-label="选中语言的分类路径"
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.stopPropagation();
          close();
        }
      }}
    >
      <header>
        <button type="button" onClick={close} autoFocus>
          ← 返回谱系
        </button>
        <span>Glottolog · {roots.size} 个分类起点</span>
      </header>
      <div tabIndex={0}>
        {!!missing.length && <p>没有对应分类节点的语言 · {missing.join("、")}</p>}
        {!!roots.size && <ul>{[...roots].map(branch)}</ul>}
      </div>
    </section>
  );
}
