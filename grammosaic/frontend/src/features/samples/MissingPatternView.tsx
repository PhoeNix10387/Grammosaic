import { savedMeasurementReason } from "./sampleReasons";
import { explorationColumnId } from "./explorationColumns";
import { useState } from "react";
import type { ExplorationResult } from "../../shared/api/workspace";
import { formatNumber } from "../../shared/formatNumber";
import {
  completenessColors,
  GroupCoverageView,
  type GroupCoverageSelection,
} from "./GroupCoverageView";
import "./MissingPatternView.css";

type Summary = NonNullable<ExplorationResult["descriptive"]>;

function FrequencyBar({
  units,
  scale,
  common,
}: {
  units: number | null | undefined;
  scale: number | null | undefined;
  common?: boolean;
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
      className={`missing-frequency-track${common ? " is-common" : ""}`}
      aria-hidden="true"
    >
      <span style={{ width: `${(100 * units) / scale}%` }} />
    </span>
  );
}

export function MissingPatternView({
  value,
  name,
  reasonLabel,
  unitLabel,
  recordUnit,
  onCommonSelection,
  onPatternSelection,
  selectedPattern,
  selectedObjects,
  selectedCoverage,
  onCoverageSelection,
}: {
  value: Summary;
  name: (id: string) => string;
  reasonLabel: (reason: string) => string;
  unitLabel: (unit: string) => string;
  recordUnit: (id: string) => string;
  onCommonSelection?: () => void;
  onPatternSelection?: (reasons: Record<string, string>) => void;
  selectedPattern?: Record<string, string> | null;
  selectedObjects?: string[];
  selectedCoverage?: GroupCoverageSelection | null;
  onCoverageSelection?: (
    keys: string[],
    selection: GroupCoverageSelection,
  ) => void;
}) {
  const [reading, setReading] = useState(
    selectedCoverage ? "coverage" : "joint",
  );
  const [rowPage, setRowPage] = useState<number | null>(null);
  const [localColumn, setLocalColumn] = useState("");
  const [originalPage, setOriginalPage] = useState(0);
  const [selected, setSelected] = useState<Record<string, string> | null>(null);
  const paired = value.basis === "language_equal_paired";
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
    (a, b) => b.units - a.units,
  );
  const rows = [
    {
      reasons: {} as Record<string, string>,
      units: value.common_units,
      cause_groups: null,
    },
    ...patterns,
  ];
  const sameUnit = value.candidate_unit === value.missing_pattern_unit;
  const candidateScale = value.candidate_units;
  const patternUsesCandidateScale = sameUnit && candidateScale > 0;
  const patternScale = patternUsesCandidateScale
    ? candidateScale
    : patterns[0]?.units;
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
  return (
    <div
      className="description-missing missing-pattern-view"
      style={completenessColors}
    >
      <label className="missing-reading">
        完整性读法{" "}
        <select
          aria-label="完整性读法"
          value={reading}
          onChange={(e) => setReading(e.target.value)}
        >
          <option value="joint">共同样本与缺失组合</option>
          <option value="original">各变量原记录完整性</option>
          <option value="coverage">语系／Area 覆盖</option>
          <option value="sample">候选与共同样本</option>
        </select>
      </label>
      {reading === "coverage" || reading === "sample" ? (
        <GroupCoverageView
          value={value}
          name={name}
          mode={reading}
          selectedObjects={selectedObjects}
          selectedCoverage={selectedCoverage}
          onSelection={onCoverageSelection}
        />
      ) : reading === "joint" ? (
        <>
          <section className="missing-overview" aria-label="共同样本概览">
            <div>
              <div className="missing-overview-heading">
                <h3>候选与共同有效</h3>
                <p>
                  计数单位 · <span>{candidateUnit}</span>
                </p>
              </div>
              <dl className="missing-overview-counts" aria-label="联合样本计数">
                <div>
                  <dt>候选</dt>
                  <dd>
                    <FrequencyBar
                      units={value.candidate_units}
                      scale={candidateScale}
                    />
                    <strong>{count(value.candidate_units)}</strong>
                  </dd>
                </div>
                <div>
                  <dt>共同有效</dt>
                  <dd>
                    <FrequencyBar
                      units={value.common_units}
                      scale={candidateScale}
                      common
                    />
                    <strong>{count(value.common_units)}</strong>
                  </dd>
                </div>
              </dl>
            </div>
            {paired && (
              <div className="missing-paired-support">
                <h3>共同有效构成</h3>
                <ul className="missing-paired-counts">
                  <li>
                    <strong>{count(value.language_count)}</strong> 种语言
                  </li>
                  <li>
                    <strong>{count(value.society_count)}</strong> 个社会
                  </li>
                  <li>
                    <strong>{count(value.contribution_count)}</strong>{" "}
                    条配对贡献
                  </li>
                  <li>
                    总权重 <strong>{formatNumber(value.total_weight)}</strong>
                  </li>
                </ul>
              </div>
            )}
          </section>
          <div className="missing-combination-toolbar">
            <div className="missing-combination-heading">
              <h3>缺失组合</h3>
              <p>
                {count(patterns.length)} 种 · {patternUnit}
              </p>
            </div>
            <div className="missing-legend" aria-label="完整性符号">
              <span>
                <i className="missing-mark is-usable" aria-hidden="true">
                  ●
                </i>
                有效
              </span>
              <span>
                <i className="missing-mark is-missing" aria-hidden="true">
                  ×
                </i>
                缺失／无配对
              </span>
              <span>
                <i className="missing-mark is-uncertain" aria-hidden="true">
                  ？
                </i>
                不确定／歧义
              </span>
              <span>
                <i className="missing-mark is-neutral" aria-hidden="true">
                  ○
                </i>
                其他状态
              </span>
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
                      <span className="missing-column-index">
                        {columns.indexOf(id) + 1}
                      </span>
                      <span>{label(id)}</span>
                    </th>
                  ))}
                  <th scope="col">频数</th>
                </tr>
              </thead>
              <tbody>
                {visible.map((index) => {
                  const row = rows[index];
                  const select = () => {
                    setSelected(row.reasons);
                    if (index === 0) onCommonSelection?.();
                    else onPatternSelection?.(row.reasons);
                  };
                  return (
                    <tr
                      key={index}
                      onClick={select}
                      data-selected={selectedIndex === index || undefined}
                    >
                      <th scope="row">
                        <button aria-pressed={selectedIndex === index}>
                          {index === 0 ? "全部有效" : `组合 ${index}`}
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
                        const status =
                          reason === "usable"
                            ? "usable"
                            : uncertain
                              ? "uncertain"
                              : knownMissing
                                ? "missing"
                                : "neutral";
                        return (
                          <td key={id} data-status={reason}>
                            <span
                              tabIndex={0}
                              className={`missing-mark is-${status}`}
                              title={`${label(id)}：${reasonLabel(reason)}`}
                              aria-label={`${label(id)}：${reasonLabel(reason)}`}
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
                                {reasonLabel(reason)}
                              </small>
                            )}
                          </td>
                        );
                      })}
                      <td className="missing-frequency">
                        <strong>{count(row.units)}</strong>
                        {index !== 0 && (
                          <FrequencyBar
                            units={row.units}
                            scale={patternScale}
                          />
                        )}
                        {index === 0 && !sameUnit && (
                          <small>{candidateUnit}</small>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="missing-combination-footer">
            {active && (
              <div className="missing-row-details" aria-label="所选组合详情">
                <strong>
                  {selectedIndex === 0 ? "全部有效" : `组合 ${selectedIndex}`} ·{" "}
                  {count(active.units)}{" "}
                  {selectedIndex === 0 ? candidateUnit : patternUnit}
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
                          const cause = group.reasons[id] ? savedMeasurementReason(reason) : reasonLabel(status);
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
                        {label(id)}：{reasonLabel(reason)}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
            {pageControls(rp, patternPages, setRowPage, "缺失组合分页")}
          </div>
        </>
      ) : (
        <>
          {value.variables.slice(op * 4, op * 4 + 4).map((item) => {
            const total = item.valid_units + item.excluded_units;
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
                  有效 {item.valid_units} / {total}{" "}
                  {recordUnit(explorationColumnId(item))}
                </span>
                <div className="description-original-reasons">
                  <strong>排除 {item.excluded_units}</strong>
                  {Object.entries(item.exclusion_reasons ?? {}).map(
                    ([reason, n]) => (
                      <span key={reason}>
                        {reasonLabel(reason)} {n}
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
