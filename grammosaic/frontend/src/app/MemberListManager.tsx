import { useMemo, useState, type ReactNode } from "react";
import { Modal } from "../shared/Modal";
import { ReadFeedback } from "../shared/ReadFeedback";
import { MemberLists, type MemberSource } from "../shared/MemberLists";
import {
  memberLists,
  type ListPage,
  type ListRule,
} from "../shared/api/memberLists";
import { workspaceApi, type Material } from "../shared/api/workspace";
import { materialLimits, sourceNumber } from "../shared/materials";
import { useObjectRead } from "../shared/useObjectRead";
import {
  materialExploration,
  type ExplorationReference,
} from "./explorationPages";
import { frameLabel, ListRuleEditor, ruleLabel } from "./ListRuleEditor";
import { loadTables } from "./tableInputs";
import type { ListTitle } from "./useMemberListTitles";
import "./member-lists.css";

type Target = { source?: MemberSource; ref?: string };
type Destinations = {
  research: string;
  available: Material[];
  active?: ExplorationReference;
  open: (source: MemberSource["source"], list?: ListTitle) => void;
  sample: (ref: string) => void;
};

export function MemberListManager({
  children,
  ...dest
}: Destinations & { children: ReactNode }) {
  const [target, setTarget] = useState<Target>();
  const actions = useMemo(
    () => ({
      keep: (source: MemberSource) => setTarget({ source }),
      browse: (ref?: string) => setTarget({ ref }),
    }),
    [],
  );
  return (
    <MemberLists.Provider value={actions}>
      {children}
      {target && (
        <ListReader
          {...dest}
          initial={target}
          close={() => setTarget(undefined)}
        />
      )}
    </MemberLists.Provider>
  );
}

function ListReader({
  initial,
  close,
  ...dest
}: Destinations & { initial: Target; close: () => void }) {
  const { research } = dest;
  const api = memberLists(research);
  const [target, show] = useState(initial);
  const [saved, setSaved] = useState<ListPage>();
  const [message, notify] = useState("");
  const [error, fail] = useState("");
  const [busy, setBusy] = useState(false);
  const directory = useObjectRead(
    !target.source && !target.ref ? research : null,
    api.all,
  );
  const cached =
    target.ref && target.ref === saved?.summary.ref ? saved : undefined;
  const current = useObjectRead((!cached && target.ref) || null, (signal) =>
    api.read(target.ref!, signal),
  );
  const page = cached ?? current.value;
  const [create, creating] = useState(false);
  const go = (next: Target) => {
    creating(false);
    show(next);
    notify("");
    fail("");
  };
  const perform = async (action: () => Promise<ListPage>) => {
    setBusy(true);
    fail("");
    notify("");
    try {
      const result = await action();
      setSaved(result);
      go({ ref: result.summary.ref });
      notify(
        result.summary.ref === target.ref
          ? "材料和筛选条件没有变化，继续使用这一版。"
          : target.ref
            ? "重筛完成，原名单仍可查阅。"
            : "名单已保存，可在研究数据表中重新打开。",
      );
    } catch (e) {
      fail((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal
      className="member-lists"
      title={
        target.source ? "保存名单" : create ? "按条件保存名单" : "样本名单"
      }
      close={busy ? undefined : close}
    >
      <div className="member-list-reader">
        {error && <p role="alert">{error}</p>}
        {message && <p role="status">{message}</p>}
        <fieldset className="member-list-content" disabled={busy}>
          {target.source || create ? (
            <SaveList
              research={research}
              selection={target.source}
              submit={(title, rule) =>
                perform(() =>
                  api.save({
                    title,
                    source: target.source?.source,
                    alongside: target.source?.alongside,
                    rule,
                  }),
                )
              }
              cancel={() => (target.source ? close() : go({}))}
            />
          ) : target.ref ? (
            <>
              <button
                className="text-button"
                type="button"
                onClick={() => go({})}
              >
                ← 全部名单
              </button>
              <ReadFeedback label="原名单" {...current} />
              {page && (
                <ListDetail
                  key={page.summary.ref}
                  {...dest}
                  page={page}
                  read={(ref) => go({ ref })}
                  reapply={async (table) =>
                    perform(async () => {
                      const ref = page.summary.ref;
                      let sample = table;
                      if (typeof table !== "string") {
                        const fresh = await workspaceApi.explore(
                          research,
                          table.query,
                        );
                        sample = fresh.descriptive.sample_ref ?? "";
                      }
                      if (typeof sample !== "string" || !sample)
                        throw new Error("目前没有可用于重筛的共同样本。");
                      return api.reapply({ ref, sample_ref: sample });
                    })
                  }
                  open={(source) => {
                    close();
                    if (
                      source.kind === "exploration" &&
                      source.query.member_list_ref === page.summary.ref
                    ) {
                      dest.open(source, page.summary);
                    } else {
                      dest.open(source);
                    }
                  }}
                  sample={(ref) => {
                    close();
                    dest.sample(ref);
                  }}
                />
              )}
            </>
          ) : (
            <>
              <div className="member-list-actions">
                <p>固定当时的记录，换用其他测量时可复查缺测和排除。</p>
                <button type="button" onClick={() => creating(true)}>
                  按条件选取
                </button>
              </div>
              <ReadFeedback label="名单目录" {...directory} />
              {directory.value?.length === 0 && (
                <p>还没有保存名单。可在地图、分布或图表中选择记录后保存。</p>
              )}
              {directory.value?.map((item) => (
                <button
                  type="button"
                  className="member-list-item"
                  key={item.ref}
                  onClick={() => go({ ref: item.ref })}
                >
                  <strong>{item.title}</strong>
                  <small>
                    {item.rule ? "可按条件重筛" : "固定名单"}　第 {item.edition}{" "}
                    版
                  </small>
                  <span>{item.count} 条　›</span>
                </button>
              ))}
            </>
          )}
        </fieldset>
        {busy && <p role="status">正在核对名单与原始记录…</p>}
      </div>
    </Modal>
  );
}

function SaveList({
  research,
  selection,
  submit,
  cancel,
}: {
  research: string;
  selection?: MemberSource;
  submit: (title: string, rule?: ListRule) => void;
  cancel: () => void;
}) {
  const source = selection?.source;
  const initial = source?.kind === "exploration" ? source.selection_label : "";
  const [name, setName] = useState(
    (
      initial ||
      (selection?.alongside
        ? "两张图的共同记录"
        : source
          ? "选中的原始记录"
          : "")
    ).slice(0, 160),
  );
  const [conditional, setConditional] = useState(!selection);
  const [rule, setRule] = useState<ListRule>();
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (name.trim() && (!conditional || rule))
          submit(name.trim(), conditional ? rule : undefined);
      }}
    >
      <label>
        名单名称
        <input
          type="text"
          required
          value={name}
          maxLength={160}
          onChange={(e) => setName(e.target.value)}
        />
      </label>
      {selection && (
        <>
          <p>
            {selection.alongside
              ? "保留两张图中共同的 " +
                selection.count +
                " 条记录，及各自的参照范围。"
              : "保留所选的原始条目或配对。换测量时，缺测和无法对应的记录会单独列出。"}
          </p>
          <label className="member-rule-choice">
            <input
              type="checkbox"
              checked={conditional}
              onChange={(e) => {
                setConditional(e.target.checked);
                setRule(undefined);
              }}
            />
            同时保留用于重筛的条件
          </label>
        </>
      )}
      {conditional && (
        <>
          {selection && (
            <p>仅当条件能重现整份名单时才会保存。手选的名单可以单独保留。</p>
          )}
          <ListRuleEditor
            research={research}
            rule={rule}
            initial={
              source?.kind === "exploration" ? source.common_sample_ref : null
            }
            onChange={setRule}
          />
        </>
      )}
      <div className="member-list-actions">
        <button type="button" className="text-button" onClick={cancel}>
          取消
        </button>
        <button
          type="submit"
          className="member-list-primary"
          disabled={!name.trim() || (conditional && !rule)}
        >
          {conditional ? "核对并保存" : "保存固定名单"}
        </button>
      </div>
    </form>
  );
}

function Members({
  rows,
  title,
  expanded,
}: {
  rows: ListPage["members"];
  title: string;
  expanded?: boolean;
}) {
  const [filter, setFilter] = useState("");
  const filtered = rows.filter((r) =>
    [r.label, ...r.language_keys, r.society_key]
      .join(" ")
      .toLowerCase()
      .includes(filter.trim().toLowerCase()),
  );
  const [limit, setLimit] = useState(50);
  return (
    <details open={expanded}>
      <summary>
        {title} {rows.length} 条
      </summary>
      {rows.length > 20 && (
        <input
          type="search"
          aria-label="在名单中查找"
          placeholder="查找名称或原始条目"
          value={filter}
          onChange={(e) => {
            setFilter(e.target.value);
            setLimit(50);
          }}
        />
      )}
      {filtered.length === 0 && filter && <p>未找到对应记录。</p>}
      <ol className="kept-rows">
        {filtered.slice(0, limit).map((m) => {
          const keys = [...m.language_keys, m.society_key]
            .filter(Boolean)
            .join(" → ");
          return (
            <li key={keys}>
              {m.label}
              {keys !== m.label && <small>{keys}</small>}
            </li>
          );
        })}
      </ol>
      {filtered.length > limit && (
        <button type="button" onClick={() => setLimit((n) => n + 100)}>
          继续显示
        </button>
      )}
    </details>
  );
}

function ListDetail({
  page,
  read,
  reapply,
  open,
  sample,
  available,
  active,
  research,
}: Destinations & {
  page: ListPage;
  read: (ref: string) => void;
  reapply: (table: string | ExplorationReference) => void;
}) {
  const { summary, source, alongside, members, removed, added } = page;
  const { ref, title, count, edition, rule, parent_ref } = summary;
  const [material, choose] = useState("");
  const [reviewRule, showRule] = useState(false);
  const tables = useObjectRead(reviewRule ? research : null, (signal) =>
    loadTables(research, signal),
  );
  const before = tables.value?.samples?.find(
    (row) => row.sample_ref === rule?.sample_ref,
  );
  const options = before
    ? tables.value?.samples?.filter(
        (t) =>
          t.sample_ref !== before.sample_ref &&
          !t.counterfactual &&
          !t.member_list_ref &&
          t.columns.length === before.columns.length &&
          t.columns.every((col) =>
            before.columns.some((prev) => prev.id === col.id),
          ),
      )
    : [];
  const [table, chooseTable] = useState("");
  const missingTable =
    !!table && !options?.some((option) => option.sample_ref === table);
  const useList = (base: ExplorationReference) =>
    open({
      kind: "exploration",
      reading: { view: "distribution" },
      query: { ...base.query, member_list_ref: ref, offset: 0 },
    });
  return (
    <>
      <div className="kept-title">
        <h3>{title}</h3>
        <span>
          第 {edition} 版　{count} 条
        </span>
      </div>
      <div className="kept-origins">
        {source && (
          <button type="button" onClick={() => open(source)}>
            {alongside
              ? "查看交集所在的图"
              : source.kind === "code"
                ? "回到原图"
                : "回到原选区"}
          </button>
        )}
        {alongside && (
          <button type="button" onClick={() => open(alongside)}>
            查看另一张图
          </button>
        )}
        {rule && (
          <button type="button" onClick={() => sample(rule.sample_ref)}>
            查看筛选原表
          </button>
        )}
        {parent_ref && (
          <button type="button" onClick={() => read(parent_ref)}>
            查看上一版
          </button>
        )}
      </div>
      {parent_ref && (
        <>
          <p>
            与上一版相比，新增 {added.length} 条，退出 {removed.length} 条。
          </p>
          {!!added.length && (
            <Members title="新增" rows={added} expanded={added.length <= 3} />
          )}
          {!!removed.length && (
            <Members
              title="退出"
              rows={removed}
              expanded={removed.length <= 3}
            />
          )}
        </>
      )}
      {count > 0 && (
        <section className="member-list-lookup">
          {available.length ? (
            <>
              <label>
                用这份名单查另一项测量
                <select
                  value={material}
                  onChange={(e) => choose(e.target.value)}
                >
                  <option value="">选择已保存的测量</option>
                  {available.map((m) => (
                    <option key={m.id} value={m.id}>
                      {[
                        sourceNumber(m.measurement.id),
                        m.name,
                        materialLimits(m),
                      ]
                        .filter(Boolean)
                        .join("　")}
                    </option>
                  ))}
                </select>
              </label>
              <button
                type="button"
                disabled={!available.some((m) => m.id === material)}
                className="member-list-primary"
                onClick={() => useList(materialExploration([material]))}
              >
                查看分布
              </button>
            </>
          ) : (
            <p>可先从查找与导入中选取测量，再从数据表打开这份名单。</p>
          )}
          {active && active.query.member_list_ref !== ref && (
            <button
              type="button"
              className="text-button"
              onClick={() => useList(active)}
            >
              用这份名单看当前工作页的材料
            </button>
          )}
        </section>
      )}
      {rule && (
        <section className="kept-rule">
          <p>{ruleLabel(rule, page.rule_columns)}</p>
          <button
            type="button"
            aria-expanded={reviewRule}
            onClick={() => showRule((v) => !v)}
          >
            按条件重筛
          </button>
          {reviewRule && (
            <>
              <ReadFeedback label="可用样本表" {...tables} />
              {before && (
                <>
                  <p>
                    {options?.length || missingTable
                      ? "选择同一组测量的新范围。"
                      : "重新读取这几项测量的当前版本。"}
                    重筛会另存一版，先前的图表和引文仍指向原名单。
                  </p>
                  {(!!options?.length || missingTable) && (
                    <label>
                      重筛依据
                      <select
                        value={table}
                        onChange={(e) => chooseTable(e.target.value)}
                      >
                        {missingTable && (
                          <option value={table} disabled>
                            所选样本表不可用，请重新选择
                          </option>
                        )}
                        <option value="">重新读取这几项测量的当前版本</option>
                        {options?.map((s, i) => (
                          <option value={s.sample_ref} key={s.sample_ref}>
                            {i + 1}　{frameLabel(s)}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                  {table && !missingTable && (
                    <button
                      type="button"
                      className="text-button"
                      onClick={() => sample(table)}
                    >
                      先查看所选样本表
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={missingTable || tables.pending}
                    className="member-list-primary"
                    onClick={() => {
                      if (table) return reapply(table);
                      const base = materialExploration(
                        before.columns.map((c) => c.id),
                      );
                      if (before.matching) {
                        base.query.matching_language_source =
                          before.matching.language_source;
                        base.query.society_collection_id =
                          before.matching.society_collection_id;
                        base.query.pairing_from = before.matching.reused_from;
                      }
                      reapply(base);
                    }}
                  >
                    核对变化并保存
                  </button>
                </>
              )}
              {tables.value && !before && (
                <p>无法找到原筛选表，请先核对它的来源。</p>
              )}
            </>
          )}
        </section>
      )}
      {members.length > 0 && <Members title="原始记录" rows={members} />}
    </>
  );
}
