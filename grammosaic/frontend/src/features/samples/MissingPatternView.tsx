import type { ColumnMembers } from "./explorationMembers";
import { selectedExplorationSites } from "./explorationMap";
import { languageCountUnit, languageEntries, sampleReason } from "./sampleReasons";
import { explorationColumnId } from "./explorationColumns";
import { Fragment, useId, useMemo, useState } from "react";
import type { ExplorationResult } from "../../shared/api/workspace";
import {
  completenessColors,
  GroupCoverageView,
} from "./GroupCoverageView";
import { type GroupCoverageSelection } from "./coverageSelection";
import "./MissingPatternView.css";
import { PatternComparison } from "./PatternComparison";
import type { PatternContext } from "./patternComparison";

type Summary = NonNullable<ExplorationResult["descriptive"]>;
const patternKey = (reasons: Record<string, string>) =>
  JSON.stringify(Object.entries(reasons).sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0));

// The summary supplies counts even when the detail has not been requested.
// Only use individual sites to label the side of a specific missing pattern.
function patternPopulations(value: Summary) {
  if (value.basis !== "language_equal_paired") return;
  const sites = value.sample_sites;
  if (!sites || sites.length !== value.candidate_units) return;
  const populations = new Map<string, Set<"语言" | "社会">>();
  for (const site of sites) {
    if (!site.reasons?.__link__) continue;
    const key = patternKey(site.reasons);
    if (!populations.has(key)) populations.set(key, new Set());
    populations.get(key)!.add(site.society_key ? "社会" : "语言");
  }
  return populations;
}

function patternName(reasons: Record<string, string>, source?: string) {
  if (!Object.keys(reasons).length) return "全部有效";
  const values = Object.entries(reasons).filter(
    ([id, reason]) => id !== "__link__" && reason !== "no_corresponding_object",
  );
  if (reasons.__link__) return source
    ? source + "未配对" + (values.length ? "且有缺口" : "")
    : values.length ? "未配对且有缺口" : "仅未配对";
  if (values.length > 1) return `${values.length} 项不可用`;
  return sampleReason(values[0]?.[1] ?? Object.values(reasons)[0]);
}

function reasonStatus(reason: string) {
  const uncertain = [
    "unknown",
    "uncertain",
    "mixed",
    "undetermined",
    "multiple_observations",
    "multiple_original_observations",
    "ambiguous_language_identity",
  ].includes(reason);
  const knownMissing = [
    "missing",
    "source_missing",
    "no_observation",
    "not_applicable",
    "transform_undefined",
    "null_value",
    "empty_value",
    "no_pair",
    "no_fixed_pair",
    "missing_society_code",
    "no_eligible_candidate",
    "coordinate_unresolved",
    "fixed_language_outside_scope",
    "fixed_society_outside_scope",
    "matching_language_record_unavailable",
  ].includes(reason);
  return reason === "usable"
      ? "usable"
      : uncertain
        ? "uncertain"
        : knownMissing
          ? "missing"
          : "neutral";
}

function FrequencyBar({
  units,
  scale,
}: {
  units: number | null | undefined;
  scale: number | null | undefined;
}) {
  if (
    units == null ||
    scale == null ||
    scale <= 0 ||
    units < 0 ||
    units > scale
  )
    return null;
  return (
    <span
      className="missing-frequency-track"
      aria-hidden="true"
    >
      <span style={{ width: `${(100 * units) / scale}%` }} />
    </span>
  );
}

export function MissingPatternView({
  value,
  name,
  unitLabel,
  recordUnit,
  onCommonSelection,
  onPatternSelection,
  patternContext,
  selectedPattern,
  selectedObjects,
  members,
  linkedSites,
  scoped,
  onObjectSelection,
  selectedCoverage,
  onCoverageSelection,
}: {
  value: Summary;
  name: (id: string) => string;
  unitLabel: (unit: string) => string;
  recordUnit: (id: string) => string;
  onCommonSelection?: () => void;
  onPatternSelection?: (reasons: Record<string, string>) => void;
  patternContext?: PatternContext;
  selectedPattern?: Record<string, string> | null;
  selectedObjects?: string[];
  scoped?: boolean;
  linkedSites?: Summary["sample_sites"];
  members?: Map<string, ColumnMembers>;
  onObjectSelection?: (keys: string[]) => void;
  selectedCoverage?: GroupCoverageSelection | null;
  onCoverageSelection?: (
    keys: string[],
    selection: GroupCoverageSelection,
  ) => void;
}) {
  const detailsId = useId();
  const single = (value.sample_column_ids ?? value.sample_variables).length === 1;
  const [reading, setReading] = useState(
    selectedCoverage?.status === "candidate" || selectedCoverage?.status === "not_common"
      ? "sample"
      : selectedCoverage ? "coverage" : single && selectedPattern == null ? "original" : "joint",
  );
  const [rowPage, setRowPage] = useState<number | null>(null);
  const [localColumn, setLocalColumn] = useState("");
  const [originalPage, setOriginalPage] = useState(0);
  const [selected, setSelected] = useState<Record<string, string> | null>(null);
  const paired = value.basis === "language_equal_paired";
  const links = value.pair_coverage;
  const compare = !paired && !single && value.candidate_units > 0 &&
    value.sample_sites?.length === value.candidate_units && patternContext;
  const selection = new Set(selectedObjects);
  const linked = new Map<string, number>();
  if (selection.size && value.sample_sites?.length === value.candidate_units)
    for (const site of linkedSites ?? selectedExplorationSites(value.sample_sites, selectedObjects ?? [])) {
      const key = patternKey(site.reasons ?? {});
      linked.set(key, (linked.get(key) ?? 0) + 1);
    }
  const populations = useMemo(() => patternPopulations(value), [value]);
  const sourcePopulation = (reasons: Record<string, string>) => {
    const sources = populations?.get(patternKey(reasons));
    return sources?.size === 1 ? [...sources][0] : undefined;
  };
  const rowName = (reasons: Record<string, string>) => patternName(reasons, sourcePopulation(reasons));
  const rowUnit = (reasons: Record<string, string>) => {
    if (!reasons.__link__) return "对";
    const source = sourcePopulation(reasons);
    return source === "社会" ? "个社会" : source === "语言" ? languageCountUnit : "条未配对记录";
  };
  const columns = [
    ...new Set([
      ...(value.sample_column_ids ?? value.sample_variables),
      ...(paired ? ["__link__"] : []),
      ...value.missing_patterns.flatMap(({ reasons }) => Object.keys(reasons)),
    ]),
  ];
  const label = (id: string) => (id === "__link__" ? "固定配对" : name(id));
  const scopedColumn =
    columns.length > 8 && columns.includes(localColumn) ? localColumn : "";
  const visibleColumns = scopedColumn ? [scopedColumn] : columns;
  const patterns = [...value.missing_patterns].sort(
    (a, b) => (links ? Number(!!a.reasons.__link__) - Number(!!b.reasons.__link__) : 0) || b.units - a.units,
  );
  const rows = [
    {
      reasons: {} as Record<string, string>,
      units: value.common_units,
      cause_groups: null,
      additional_exclusions: null,
    },
    ...patterns,
  ];
  const sameUnit = value.candidate_unit === value.missing_pattern_unit;
  const candidateScale = value.candidate_units;
  const patternUsesCandidateScale = !paired && sameUnit && candidateScale > 0;
  const patternScale = patternUsesCandidateScale
    ? candidateScale
    : patterns[0]?.units;
  const presentStatuses = new Set(patterns.flatMap(pattern => Object.values(pattern.reasons).map(reasonStatus)));
  const candidateUnit = unitLabel(value.candidate_unit);
  const patternUnit = unitLabel(value.missing_pattern_unit);
  const count = (n: number | null | undefined) =>
    n == null ? "未提供" : n.toLocaleString("zh-CN");
  const pageControls = (
    page: number,
    total: number,
    change: (n: number) => void,
    title: string,
  ) =>
    total > 1 && (
      <nav className="description-pages" aria-label={title}>
        <button
          disabled={page === 0}
          aria-label={`${title}上一页`}
          onClick={() => change(page - 1)}
        >
          ‹
        </button>
        <span>
          {page + 1} / {total}
        </span>
        <button
          disabled={page + 1 >= total}
          aria-label={`${title}下一页`}
          onClick={() => change(page + 1)}
        >
          ›
        </button>
      </nav>
    );
  const activeReasons =
    selectedPattern === undefined ? selected : selectedPattern;
  const selectedIndex =
    activeReasons == null
      ? -1
      : rows.findIndex(
          ({ reasons }) =>
            Object.keys(reasons).length === Object.keys(activeReasons).length &&
            Object.entries(reasons).every(
              ([id, reason]) => activeReasons[id] === reason,
            ),
        );
  const active = rows[selectedIndex];
  const sharedCauseColumns = active?.cause_groups?.every(({ reasons }) => {
    const all = Object.keys(active.reasons).map(
      (col) => reasons[col] ?? active.reasons[col],
    );
    return new Set(all).size === 1;
  });
  const patternPages = Math.ceil(patterns.length / 6);
  const rp = Math.min(
    rowPage ?? Math.max(0, Math.floor((selectedIndex - 1) / 6)),
    Math.max(0, patternPages - 1),
  );
  const op = Math.min(
    originalPage,
    Math.max(0, Math.ceil(value.variables.length / 4) - 1),
  );
  const visible = [
    0,
    ...patterns.slice(rp * 6, rp * 6 + 6).map((_, i) => rp * 6 + i + 1),
  ];
  const details = active && (
    <div id={detailsId} className="missing-row-details" aria-label="所选组合详情">
      <strong>
        {rowName(active.reasons)}　
        {count(active.units)}{" "}
        {paired && (links || !active.reasons.__link__) ? rowUnit(active.reasons) : selectedIndex === 0 ? candidateUnit : patternUnit}
      </strong>
      {active.cause_groups?.length ? (
        <>
          {sharedCauseColumns && (
            <p>{Object.keys(active.reasons).map(label).join("、")}</p>
          )}
          <dl className="missing-cause-counts">
            {active.cause_groups.map((group) => {
              const byCause = new Map<string, string[]>();
              for (const [id, status] of Object.entries(
                active.reasons,
              )) {
                const reason = group.reasons[id] ?? status;
                const cause = sampleReason(reason);
                byCause.set(cause, [
                  ...(byCause.get(cause) ?? []),
                  label(id),
                ]);
              }
              return (
                <div key={JSON.stringify(group.reasons)}>
                  <dt>
                    {Array.from(byCause, ([cause, names]) =>
                      sharedCauseColumns
                        ? cause
                        : names.join("、") + "：" + cause,
                    ).join("；")}
                  </dt>
                  <dd>{count(group.units)}</dd>
                </div>
              );
            })}
          </dl>
        </>
      ) : selectedIndex === 0 ? (
        <p>
          所有共同样本变量均唯一有效{paired ? "，并有固定配对" : ""}。
        </p>
      ) : (
        <ul>
          {Object.entries(active.reasons).map(([id, reason]) => (
            <li key={id}>
              {label(id)}：{sampleReason(reason)}
            </li>
          ))}
        </ul>
      )}
      {Object.values(active.reasons).includes("ambiguous_language_identity") && (
        <p>
          同一来源有多个语言条目共用一个 Glottocode。跨库配对先核对条目，再看取值。
          即使只有一条记录了这个变量，也无法仅凭编号确定应当配哪一条。
        </p>
      )}
      {active.additional_exclusions && (
        <div aria-label="重叠的排除原因">
          <strong>其中还受到以下限制</strong>
          <ul>{Object.entries(active.additional_exclusions).flatMap(([id, causes]) =>
            Object.entries(causes).map(([reason, n]) =>
              <li key={JSON.stringify([id, reason])}>{label(id)}：{sampleReason(reason)}（{count(n)} {patternUnit}）</li>
            )
          )}</ul>
          <small>这些成员已计入本组，同一成员可能出现在多项原因中。</small>
        </div>
      )}
    </div>
  );
  return (
    <div
      className="description-missing missing-pattern-view"
      style={completenessColors}
    >
      <label className="missing-reading">
        查看
        <select
          aria-label="完整性读法"
          value={reading}
          onChange={(e) => setReading(e.target.value)}
        >
          <option value="joint">{single ? "有效与缺失原因" : "共同样本与缺失组合"}</option>
          {compare && <option value="matrix">逐列核对缺失原因</option>}
          <option value="original">{single ? "原记录覆盖" : "各变量原记录覆盖"}</option>
          {!!value.grouped_coverage?.some(group => group.rows.length) && <>
          <option value="coverage">{compare ? "全体候选的分组覆盖" : "语系／Area 覆盖"}</option>
          <option value="sample">{compare ? "全体候选与共同样本比较" : "分组比较候选与共同样本"}</option>
          </>}
        </select>
      </label>
      {reading === "joint" && compare ? (
        <PatternComparison value={value} name={name} pattern={selectedPattern} context={compare} />
      ) : reading === "coverage" || reading === "sample" ? (
        <>
        {selectedPattern && <p>下表为全体候选。<button type="button" className="text-button"
          onClick={() => setReading("joint")}>返回所选组合</button></p>}
        <GroupCoverageView
          value={value}
          name={name}
          mode={reading}
          selectedObjects={selectedObjects}
          selectedCoverage={selectedCoverage}
          onSelection={onCoverageSelection}
        />
        </>
      ) : reading === "joint" || reading === "matrix" ? (
        <>
          <section className="missing-overview" aria-label="共同样本概览">
            <div>
              <div className="missing-overview-heading">
                <h3>{paired ? "共同可用的配对" : single ? "有效记录" : "共同样本"}</h3>
                {!paired && <span>{candidateUnit}</span>}
              </div>
              <div className="missing-overview-counts">
                <strong>{count(value.common_units)}</strong>
                {paired
                  ? <span>{links ? " / " + count(links.pairs) + " 对实际配对" : " 对"}</span>
                  : <span> / {count(value.candidate_units)} 候选</span>}
              </div>
              {(!paired || links) && (
                <div className="missing-overview-support">
                  <FrequencyBar units={value.common_units} scale={links?.pairs ?? candidateScale} />
                  <span>{links ? "已配对但不可用 " + count(links.pairs - value.common_units) + " 对"
                    : "未纳入 " + count(candidateScale - value.common_units)}</span>
                </div>
              )}
            </div>
            {paired && (
              <div className="missing-paired-support">
                <h3>{languageEntries(value.language_count)}，{count(value.society_count)} 个社会</h3>
                <p>{scoped ? "每对保留它在完整样本中的权重。" : "语言侧各对象等权。一个对象对应多个社会时，平分这份权重。"}</p>
                {links && <p>实际配对涉及 {languageEntries(links.paired_languages)}。另有 {languageEntries(links.unpaired_languages)}、{count(links.unpaired_societies)} 个社会未配对。</p>}
              </div>
            )}
          </section>
          <div className="missing-combination-toolbar">
            <div className="missing-combination-heading">
              <h3>缺失组合</h3>
              <p>
                {links && sameUnit
                  ? "先列已有配对，再列未配对记录。各行互不重叠。"
                  : count(patterns.length) + " 种（" + patternUnit + "）"}
              </p>
            </div>
            <div className="missing-legend" aria-label="完整性符号">
              <span>
                <i className="missing-mark is-usable" aria-hidden="true">
                  ●
                </i>
                有效
              </span>
              {presentStatuses.has("missing") && <span>
                <i className="missing-mark is-missing" aria-hidden="true">
                  ×
                </i>
                缺失／无配对
              </span>}
              {presentStatuses.has("uncertain") && <span>
                <i className="missing-mark is-uncertain" aria-hidden="true">
                  ？
                </i>
                不确定／歧义
              </span>}
              {presentStatuses.has("neutral") && <span>
                <i className="missing-mark is-neutral" aria-hidden="true">
                  ○
                </i>
                其他状态
              </span>}
            </div>
          </div>
          {columns.length > 8 && (
            <label className="missing-reading">
              显示变量
              <select
                value={scopedColumn}
                onChange={(e) => setLocalColumn(e.target.value)}
              >
                <option value="">全部 {columns.length} 列（可横向滚动）</option>
                {columns.map((id) => (
                  <option key={id} value={id}>
                    {label(id)}
                  </option>
                ))}
              </select>
            </label>
          )}
          <div
            className="missing-matrix-scroll"
            role="region"
            aria-label="缺失组合矩阵"
            tabIndex={0}
          >
            <table
              aria-label="联合完整性组合"
              style={{
                minWidth: `calc(var(--missing-combination-width) + ${visibleColumns.length * 64}px + var(--missing-frequency-width))`,
              }}
            >
              <colgroup>
                <col className="missing-combination-column" />
                {visibleColumns.map((id) => (
                  <col key={id} />
                ))}
                <col className="missing-frequency-column" />
              </colgroup>
              <thead>
                <tr>
                  <th scope="col">组合</th>
                  {visibleColumns.map((id) => (
                    <th
                      key={id}
                      scope="col"
                      title={label(id)}
                      aria-label={label(id)}
                    >

                      <span>{label(id)}</span>
                    </th>
                  ))}
                  <th scope="col">频数</th>
                </tr>
              </thead>
              <tbody>
                {visible.map((index) => {
                  const row = rows[index];
                  const overlap = linked.get(patternKey(row.reasons));
                  const select = () => {
                    setSelected(row.reasons);
                    if (index === 0) onCommonSelection?.();
                    else onPatternSelection?.(row.reasons);
                  };
                  return (
                    <Fragment key={index}>
                      <tr
                        onClick={select}
                        data-selected={selectedIndex === index || undefined}
                      >
                        <th scope="row">
                          <button
                            aria-label={index ? rowName(row.reasons) + "，" + Object.entries(row.reasons)
                              .map(([id, reason]) => label(id) + " " + sampleReason(reason)).join("，") : undefined}
                            aria-pressed={selectedIndex === index} aria-controls={selectedIndex === index ? detailsId : undefined}>
                            {rowName(row.reasons)}
                          </button>
                          {scopedColumn && index !== 0 && (
                            <small className="missing-hidden-reasons">
                              其余列原因{" "}
                              {
                                Object.keys(row.reasons).filter(
                                  (id) => id !== scopedColumn,
                                ).length
                              }
                            </small>
                          )}
                        </th>
                        {visibleColumns.map((id) => {
                          const reason = row.reasons[id] ?? "usable";
                          const status = reasonStatus(reason);
                          return (
                            <td key={id} data-status={reason}>
                              <span
                                className={`missing-mark is-${status}`}
                                title={`${label(id)}：${sampleReason(reason)}`}
                                aria-label={`${label(id)}：${sampleReason(reason)}`}
                              >
                                {status === "usable"
                                  ? "●"
                                  : status === "uncertain"
                                    ? "？"
                                    : status === "missing"
                                      ? "×"
                                      : "○"}
                              </span>
                              {reason !== "usable" && (
                                <small className="missing-reason-label">
                                  {sampleReason(reason)}
                                </small>
                              )}
                            </td>
                          );
                        })}
                        <td className="missing-frequency">
                          <div className="missing-frequency-content">
                            <strong>{count(row.units)}</strong>
                            {!!overlap && <small className="distribution-highlight">高亮 {overlap}</small>}
                            {paired && sameUnit && <span className="missing-frequency-unit">{rowUnit(row.reasons)}</span>}
                            {index !== 0 && (!paired || !sameUnit || (!!links && !row.reasons.__link__)) && (
                              <FrequencyBar
                                units={row.units}
                                scale={links && sameUnit ? links.pairs : patternScale}
                              />
                            )}
                            {index === 0 && !sameUnit && (
                              <small>{candidateUnit}</small>
                            )}
                          </div>
                        </td>
                      </tr>
                      {selectedIndex === index && (
                        <tr className="missing-selection-detail">
                          <td colSpan={visibleColumns.length + 2}>{details}</td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="missing-combination-footer">
            {!visible.includes(selectedIndex) && details}
            {pageControls(rp, patternPages, setRowPage, "缺失组合分页")}
          </div>
        </>
      ) : (
        <>
          {value.variables.slice(op * 4, op * 4 + 4).map((item) => {
            const total = item.valid_units + item.excluded_units;
            const column = members?.get(explorationColumnId(item));
            const mark = (label: string, keys?: Iterable<string>) => {
              if (!keys || !onObjectSelection) return label;
              const objects = [...keys];
              const highlighted = objects.filter(key => selection.has(key)).length;
              return objects.length ? <button className="text-button" onClick={() => onObjectSelection(objects)}>
                {label}{!!highlighted && <span className="distribution-highlight">高亮 {highlighted}</span>}
              </button> : label;
            };
            return (
              <div
                className="description-completeness"
                key={explorationColumnId(item)}
              >
                <strong>{name(explorationColumnId(item))}</strong>
                <div
                  className="description-completeness-track"
                  role="img"
                  aria-label={`${name(explorationColumnId(item))}：有效 ${item.valid_units}，排除 ${item.excluded_units}`}
                >
                  <span
                    style={{
                      width: `${total ? (100 * item.valid_units) / total : 0}%`,
                    }}
                  />
                </div>
                <span>
                  {mark(`有效 ${item.valid_units}`, column?.valid)} / {total}{" "}
                  {recordUnit(explorationColumnId(item))}
                </span>
                <div className="description-original-reasons">
                  <strong>{mark(`排除 ${item.excluded_units}`, column?.excluded)}</strong>
                  {Object.entries(item.exclusion_reasons ?? {}).map(
                    ([reason, n]) => (
                      <span key={reason}>
                        {mark(`${sampleReason(reason)} ${n}`, column?.reasons.get(reason)?.length === n ? column.reasons.get(reason) : undefined)}
                      </span>
                    ),
                  )}
                </div>
              </div>
            );
          })}
          {pageControls(
            op,
            Math.ceil(value.variables.length / 4),
            setOriginalPage,
            "变量完整性",
          )}
          <small>
            各变量使用自身原记录；不以不同来源记录数相减估计共同缺失。
          </small>
        </>
      )}
    </div>
  );
}
