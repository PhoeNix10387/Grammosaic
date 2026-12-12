import { useState } from "react";
import "./MaterialScopeEditor.css";
import type { Material } from "../../shared/api/workspace";

type LanguageScope = Extract<Material["scope"], { kind: "language" }>;
type SocietyScope = Extract<Material["scope"], { kind: "society" }>;
export type MaterialScopeOptions = {
  nodes: { id: string; name: string; parent_id?: string | null }[];
  areas: string[];
};

export function MaterialScopeEditor({
  options,
  languageScope,
  societyScope,
  languageCount,
  societyCount,
  onLanguageChange,
  onSocietyChange,
  disabled = false,
  sampleComposition,
}: {
  options: MaterialScopeOptions;
  languageScope: LanguageScope | null;
  societyScope: SocietyScope | null;
  languageCount: number;
  societyCount: number;
  onLanguageChange: (scope: LanguageScope) => void;
  onSocietyChange: (scope: SocietyScope) => void;
  disabled?: boolean;
  sampleComposition?: {
    family_composition?: { root: string | null; units: number }[];
    area_composition?: { area: string | null; units: number }[];
  };
}) {
  const [search, setSearch] = useState({ language: "", society: "" });
  const [ascending, setAscending] = useState({
    language: false,
    society: false,
  });
  const parents = new Map(
    options.nodes.map((node) => [node.id, node.parent_id]),
  );
  const ancestors = (id: string) => {
    const lineage: string[] = [];
    for (let parent = parents.get(id); parent; parent = parents.get(parent))
      lineage.push(parent);
    return lineage;
  };
  const side = (kind: "language" | "society") => {
    const language = kind === "language";
    const count = language ? languageCount : societyCount;
    if (!count) return null;
    const scope = language ? languageScope : societyScope;
    const include =
      scope?.kind === "language" ? scope.family_roots : scope?.society_areas;
    const exclude =
      (scope?.kind === "language"
        ? scope.excluded_family_roots
        : scope?.excluded_society_areas) ?? [];
    const mode = scope == null ? "mixed" : include == null ? "all" : "groups";
    const included = new Set(include);
    const excluded = new Set(exclude);
    const includedBranches = new Set(
      language
        ? (include ?? [])
            .filter(
              (id) =>
                !excluded.has(id) &&
                !ancestors(id).some((parent) => excluded.has(parent)),
            )
            .flatMap(ancestors)
        : [],
    );
    const excludedBranches = new Set(
      language ? exclude.flatMap(ancestors) : [],
    );
    const entries = language
      ? sampleComposition?.family_composition?.map(
          (item) => [item.root ?? "__unknown__", item.units] as const,
        )
      : sampleComposition?.area_composition?.map(
          (item) => [item.area ?? "__unknown__", item.units] as const,
        );
    const counts = new Map(entries);
    const choices = (
      language
        ? options.nodes.filter(
            (node) =>
              !node.parent_id ||
              search[kind] ||
              include?.includes(node.id) ||
              exclude.includes(node.id),
          )
        : options.areas.map((id) => ({
            id,
            name: id === "__unknown__" ? "未知 Area" : id,
          }))
    )
      .filter((choice) =>
        choice.name
          .toLocaleLowerCase()
          .includes(search[kind].toLocaleLowerCase()),
      )
      .sort((a, b) => {
        const difference = (counts.get(a.id) ?? 0) - (counts.get(b.id) ?? 0);
        return (
          (ascending[kind] ? difference : -difference) ||
          a.name.localeCompare(b.name)
        );
      });
    const update = (included: string[] | null, excluded = exclude) => {
      if (language)
        onLanguageChange({
          kind: "language",
          family_roots: included,
          excluded_family_roots: excluded,
        });
      else
        onSocietyChange({
          kind: "society",
          society_areas: included,
          excluded_society_areas: excluded,
        });
    };
    const countLabel = language ? "语言数" : "社会数";
    const scopeLabel = language ? "谱系" : "Area";
    return (
      <fieldset disabled={disabled} key={kind}>
        <legend>
          {language ? "语言材料 · 谱系" : "社会材料 · Area"} · {count} 项
        </legend>
        <div className="material-scope-list-tools">
          <select
            aria-label={language ? "语言包含范围" : "社会包含范围"}
            value={mode}
            onChange={(event) =>
              update(event.target.value === "all" ? null : (include ?? []))
            }
          >
            {scope == null && (
              <option value="mixed" disabled>
                混合范围 · 选择统一方式
              </option>
            )}
            <option value="all">全部来源（可排除）</option>
            <option value="groups">仅纳入所选分类</option>
          </select>
          {mode !== "mixed" && (
            <>
              <input
                type="search"
                aria-label={language ? "查找谱系范围" : "查找 Area 范围"}
                placeholder={language ? "查找谱系" : "查找 Area"}
                value={search[kind]}
                onChange={(event) =>
                  setSearch((value) => ({
                    ...value,
                    [kind]: event.target.value,
                  }))
                }
              />
              <button
                type="button"
                aria-label={`切换${scopeLabel}样本数排序`}
                disabled={!entries}
                onClick={() =>
                  setAscending((value) => ({ ...value, [kind]: !value[kind] }))
                }
              >
                {countLabel} {ascending[kind] ? "↑" : "↓"}
              </button>
            </>
          )}
        </div>
        {mode === "mixed" ? (
          <p>
            选择后为本侧全部 {count}{" "}
            项材料设置同一范围。尚未设置的范围分别保留。
          </p>
        ) : (
          <div
            className={`material-scope-list material-scope-list--${mode}`}
            role="group"
            aria-label={language ? "谱系范围列表" : "Area 范围列表"}
          >
            <div className="material-scope-list-heading">
              <span>分类与范围状态</span>
              <span title={`原保存范围的共同样本${countLabel}`}>
                原范围{countLabel}
              </span>
              {mode === "groups" && <span>纳入</span>}
              <span>排除</span>
            </div>
            {choices.map(({ id, name }) => {
              const lineage = language ? ancestors(id) : [];
              const excludedByParent = lineage.some((parent) =>
                excluded.has(parent),
              );
              const isExcluded = excluded.has(id);
              const isSelected = included.has(id) && !isExcluded;
              const admitted =
                mode === "all" ||
                isSelected ||
                lineage.some((parent) => included.has(parent));
              const status = isExcluded
                ? "已排除"
                : excludedByParent
                  ? "上级已排除"
                  : admitted
                    ? excludedBranches.has(id)
                      ? "有下级排除"
                      : "纳入"
                    : includedBranches.has(id)
                      ? "纳入部分下级"
                      : "未纳入";
              const units = counts.get(id);
              return (
                <div className="material-scope-choice" key={id}>
                  <span className="material-scope-choice-name">
                    <span title={name}>{name}</span>
                    <small>{status}</small>
                  </span>
                  <span>
                    {units?.toLocaleString() ??
                      (entries && !(language && parents.get(id)) ? "0" : "—")}
                  </span>
                  {mode === "groups" && (
                    <input
                      type="checkbox"
                      aria-label={`纳入 ${name}`}
                      checked={isSelected}
                      disabled={excludedByParent}
                      onChange={(event) =>
                        update(
                          event.target.checked
                            ? [...(include ?? []), id]
                            : (include ?? []).filter((value) => value !== id),
                          exclude.filter((value) => value !== id),
                        )
                      }
                    />
                  )}
                  <input
                    type="checkbox"
                    aria-label={`排除 ${name}`}
                    checked={isExcluded}
                    onChange={(event) =>
                      update(
                        include?.filter((value) => value !== id) ?? null,
                        event.target.checked
                          ? [...exclude, id]
                          : exclude.filter((value) => value !== id),
                      )
                    }
                  />
                </div>
              );
            })}
            {!choices.length && <p>没有匹配分类</p>}
          </div>
        )}
        {mode === "groups" && !include?.length && (
          <p>尚未选择分类，此范围为空。</p>
        )}
      </fieldset>
    );
  };
  return (
    <div className="material-scope-editor">
      {side("language")}
      {side("society")}
    </div>
  );
}
