import { useState } from "react";
import type { components } from "../../shared/api/generated";
import { formatNumber } from "../../shared/formatNumber";
import { TraceButton } from "../evidence/EvidenceReader";
import { request } from "../../shared/api/client";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { requestResearchAttachment } from "../../shared/ResearchElement";
import { Modal } from "../../shared/Modal";
import { ModalAssistantContext } from "../../shared/ModalAssistant";
import { useObjectRead } from "../../shared/useObjectRead";
import { SampleDiagnosis } from "./SampleDiagnosis";
import { SampleDesignPanel } from "./SampleDesignPanel";
import { CommonSampleFormation, type Sample } from "./CommonSampleFormation";
import { correspondence, denominators, proportion } from "./sampleReadings";
import "./common-sample.css";

type Reading = components["schemas"]["SampleReading"];

export function CommonSampleDialog({
  research,
  sampleRef,
  axes: supplied,
  focus,
  paired: knownPaired,
  scenarioRef,
  designRef,
  startWithFormation = !!scenarioRef || !!designRef,
  close,
}: {
  research: string;
  sampleRef: string;
  axes?: string[];
  focus?: Reading | null;
  paired?: boolean;
  startWithFormation?: boolean;
  scenarioRef?: string;
  designRef?: string;
  close: () => void;
}) {
  const [otherScope, openScope] = useState<{
    sample_ref: string;
    weighting: Reading["weighting"];
  }>();
  const [exact, setExact] = useState(false);
  const [axes, setAxes] = useState(focus?.axes ?? supplied);
  const [showRows, setShowRows] = useState(
    focus?.member_index != null || axes?.length !== 2,
  );
  const [weighting, setWeighting] = useState<Reading["weighting"]>(
    // A candidate audit counts records. Returning to the distribution restores
    // the weighting of the source exploration, not that of the audit rows.
    knownPaired && (!focus || focus.audit) ? "equal_language" : focus?.weighting ?? "members",
  );
  const [cell, setCell] = useState<Reading["cell"]>(focus?.cell);
  const [member, setMember] = useState(focus?.member_index);
  const [metric, setMetric] = useState(focus?.metric);
  const [denominator, setDenominator] = useState(false);
  const selected = cell ? proportion(metric) : undefined;
  const showMembers = (open: boolean, whole = false) => {
    setShowRows(open);
    setDenominator(whole);
    setMember(null);
    setOffset(0);
  };
  const clearPosition = () => {
    setCell(null);
    setMetric(null);
    showMembers(showRows);
  };
  const [auditOpen, openAudit] = useState(!!focus?.audit);
  const [showFormation, setShowFormation] = useState(startWithFormation);
  const [offset, setOffset] = useState(
    Math.floor((focus?.member_index ?? 0) / 20) * 20,
  );
  const table = axes?.length === 2 && !showRows;
  const body = JSON.stringify({
    sample_ref: sampleRef,
    exact_only: exact,
    view: table ? "table" : "members",
    column_ids: table || cell ? axes : undefined,
    ...(cell && { cell }),
    ...(selected && showRows && { metric: selected }),
    ...(denominator && { member_scope: "denominator" }),
    weighting,
    offset,
    limit: 20,
  });
  const read = useObjectRead(research + body, (signal) =>
    request<Sample>(`/researches/${research}/samples/read`, {
      method: "POST",
      body,
      signal,
    }),
  );
  const value = read.value;
  const categories = Object.entries(value?.columns ?? {}).filter(
    ([, col]) => col.kind !== "continuous",
  );
  const canTabulate = axes?.length === 2 || categories.length === 2;
  const single = value
    ? Object.keys(value.columns).length === 1
    : startWithFormation && !axes;
  const title = single ? "单项样本" : "共同样本";
  const paired = knownPaired ?? value?.unit === "language_society_pair";
  const part: Reading = {
    weighting,
    ...(axes?.length === 2 && (table || cell) && { axes: [axes[0], axes[1]] }),
    ...(cell && { cell }),
    ...(member != null && { member_index: member }),
    ...(metric && { metric }),
  };
  const reference = value && {
    kind: "common_sample" as const,
    sample_ref: value.sample_ref,
    sample_reading: part,
  };
  const point = value?.selected_cell;
  const total = denominator
    ? ((selected === "row_proportion"
        ? point?.row_members
        : selected === "column_proportion"
          ? point?.column_members
          : value?.count) ?? 0)
    : (point?.members ?? value?.count ?? 0);
  const weighted = weighting === "equal_language";
  const cells = value?.table;
  const counts = new Map(
    cells?.cells.map((cell) => [JSON.stringify([cell.row, cell.column]), cell]),
  );
  const unit = paired
    ? "组语言与社会配对"
    : value?.unit === "original_language"
      ? "条语言记录"
      : "条社会记录";
  const attach = (
    <button
      className="text-button sample-continue"
      onClick={() => {
        if (reference) {
          close();
          requestResearchAttachment(research, reference);
        }
      }}
    >
      {selected
        ? "用这个占比继续讨论"
        : cell
          ? "用这个格子继续讨论"
          : "用这批样本继续讨论"}{" "}
      →
    </button>
  );
  const scale = new Map<string, number>();
  for (const c of cells?.cells ?? [])
    scale.set(c.row, (scale.get(c.row) ?? 0) + c.members);
  if (auditOpen)
    return (
      <ModalAssistantContext.Provider value={null}>
        <Modal
          title="核查样本"
          close={close}
          layout="reading"
          className="research-detail-window common-sample-dialog"
        >
          <SampleDiagnosis
            research={research}
            sampleRef={sampleRef}
            initial={focus?.audit}
            back={() => openAudit(false)}
            close={close}
          />
        </Modal>
      </ModalAssistantContext.Provider>
    );
  if (otherScope)
    return (
      <CommonSampleDialog
        research={research}
        sampleRef={otherScope.sample_ref}
        focus={{ weighting: otherScope.weighting }}
        close={() => openScope(undefined)}
      />
    );
  return (
    <ModalAssistantContext.Provider value={null}>
      <Modal
        title={title}
        close={close}
        layout="reading"
        className="research-detail-window common-sample-dialog"
      >
        <section className="common-sample-reading">
          <div className="common-sample-controls">
            {!showFormation &&
              paired &&
              !sampleRef.endsWith("/exact_glottocode") && (
                <label>
                  配对范围
                  <select
                    value={exact ? "exact" : "all"}
                    onChange={(e) => {
                      setExact(e.target.value === "exact");
                      clearPosition();
                    }}
                  >
                    <option value="all">全部已配对</option>
                    <option value="exact">仅精确匹配</option>
                  </select>
                </label>
              )}
            {paired && (
              <label>
                计数方式
                <select
                  value={weighting}
                  onChange={(event) =>
                    setWeighting(
                      event.target.value === "equal_language"
                        ? "equal_language"
                        : "members",
                    )
                  }
                >
                  <option value="members">每对等权</option>
                  <option value="equal_language">每种语言等权</option>
                </select>
              </label>
            )}
            {!showFormation && canTabulate && !cell && (
              <button
                className="text-button"
                onClick={() => {
                  if (axes?.length !== 2)
                    setAxes(categories.map(([key]) => key));
                  showMembers(!showRows);
                  setMetric(null);
                }}
              >
                {showRows ? "看交叉分布" : "查看成员"}
              </button>
            )}
            {cell && !showFormation && (
              <button className="text-button" onClick={clearPosition}>
                清除选格
              </button>
            )}
            {value && !showFormation && (
              <TraceButton
                research={research}
                target={{
                  kind: "common_sample",
                  id: value.sample_ref,
                  sample_reading: part,
                }}
              />
            )}
            {value?.formation && !exact && !sampleRef.includes("/") && (
              <button className="text-button" onClick={() => openAudit(true)}>
                核查缺口与分布
              </button>
            )}
            {value && (
              <button
                className="text-button"
                onClick={() => setShowFormation(!showFormation)}
              >
                {showFormation
                  ? table
                    ? "返回交叉分布"
                    : "返回成员"
                  : "查看样本形成"}
              </button>
            )}
          </div>
          <ReadFeedback label={title} {...read} />
          {value &&
          showFormation &&
          (designRef || value.design_refs?.length) ? (
            <SampleDesignPanel
              research={research}
              sampleRef={sampleRef}
              designs={value.design_refs ?? []}
              initial={designRef}
              onOpen={openScope}
            />
          ) : null}
          {value && showFormation && (
            <CommonSampleFormation
              scenario={scenarioRef}
              research={research}
              sample={value}
              single={single}
            />
          )}
          {value && !showFormation && (
            <>
              <p className="common-sample-count">
                <strong>{value.count}</strong> {unit}
                {paired && (
                  <small>
                    涉及 {value.language_count} 种语言、{value.society_count}{" "}
                    个社会{value.match_filter ? "，仅精确匹配" : ""}
                  </small>
                )}
              </p>
              {weighted && (
                <p className="sample-weighted">
                  同一种语言的所有配对平分一份权重。以下比例按权重计算，总权重为{" "}
                  <strong>{formatNumber(value.total_weight)}</strong>。
                </p>
              )}
              {point && (
                <section aria-label="所选单元格" className="sample-cell-basis">
                  <div className="sample-cell-heading">
                    <strong>
                      {point.row_label} × {point.column_label}
                    </strong>
                    <span>
                      {point.members} {paired ? "对" : "条记录"}
                      {weighted && "，权重合计 " + formatNumber(point.weight)}
                    </span>
                    {Object.entries(point.qualifications).map(
                      ([reason, count]) => (
                        <span key={reason}>
                          {count} 对{correspondence(reason)}
                        </span>
                      ),
                    )}
                  </div>
                  <div
                    role="group"
                    aria-label="选择比较范围"
                    className="sample-rates"
                  >
                    {denominators(point).map((rate) => (
                      <button
                        key={rate.metric}
                        type="button"
                        aria-pressed={selected === rate.metric}
                        onClick={() => {
                          setMetric(rate.metric);
                          setOffset(0);
                        }}
                      >
                        <span>{rate.group}</span>
                        <span className="sample-ratio">
                          <b>{rate.percent}</b> {rate.fraction}
                        </span>
                        {rate.value != null && (
                          <span aria-hidden="true" className="sample-rate-line">
                            <span style={{ width: rate.value * 100 + "%" }} />
                          </span>
                        )}
                      </button>
                    ))}
                  </div>
                  <div className="sample-cell-actions">
                    {showRows && (
                      <button
                        className="text-button"
                        onClick={() => showMembers(false)}
                      >
                        看交叉分布
                      </button>
                    )}
                    {(!showRows || denominator) && (
                      <button
                        className="text-button"
                        onClick={() => showMembers(true)}
                      >
                        查看格内成员
                      </button>
                    )}
                    {selected && !denominator && (
                      <button
                        className="text-button"
                        onClick={() => showMembers(true, true)}
                      >
                        查看完整分母
                      </button>
                    )}
                    {!selected && (
                      <small>点选一个占比，查看它的分母或带入讨论。</small>
                    )}
                    {attach}
                  </div>
                </section>
              )}
              {cells && (
                <div className="sample-scroll sample-cross">
                  <table>
                    <caption>
                      {value.columns[cells.axes[0]].name} ×{" "}
                      {value.columns[cells.axes[1]].name}{"　"}
                      {weighted
                        ? "各格显示权重。"
                        : "每格上方是观察数，下方是该行中的比例和完整分母。"}
                    </caption>
                    <thead>
                      <tr>
                        <th scope="col">类别</th>
                        {Object.entries(cells.column_labels).map(
                          ([col, label]) => (
                            <th key={col} scope="col">
                              {label}
                            </th>
                          ),
                        )}
                      </tr>
                    </thead>
                    <tbody>
                      {Object.entries(cells.row_labels).map(([row, label]) => (
                        <tr key={row}>
                          <th scope="row">
                            {label}
                            {!weighted && (
                              <small className="sample-cross-base">
                                {scale.get(row) ?? 0} 条
                              </small>
                            )}
                          </th>
                          {Object.keys(cells.column_labels).map((col) => {
                            const point = counts.get(
                              JSON.stringify([row, col]),
                            );
                            return (
                              <td key={col}>
                                {point ? (
                                  <button
                                    type="button"
                                    aria-label={
                                      label + "，" + cells.column_labels[col]
                                    }
                                    aria-pressed={
                                      cell?.[0] === row && cell?.[1] === col
                                    }
                                    onClick={() => {
                                      setCell([row, col]);
                                      setMetric(null);
                                      setOffset(0);
                                    }}
                                  >
                                    <span>
                                      {weighted
                                        ? formatNumber(point.weight)
                                        : point.members}
                                    </span>{" "}
                                    {!weighted && !!scale.get(row) && (
                                      <small className="sample-cross-share">
                                        {Number(
                                          (
                                            (100 * point.members) /
                                            scale.get(row)!
                                          ).toFixed(1),
                                        )}
                                        %（{point.members}/{scale.get(row)}）
                                      </small>
                                    )}
                                  </button>
                                ) : (
                                  "—"
                                )}
                              </td>
                            );
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              {value.members && (
                <>
                  <div className="sample-scroll" key={offset}>
                    <table>
                      <caption>
                        {cell
                          ? (denominator ? "完整分母" : "格内成员") +
                            "（" +
                            total +
                            (paired ? " 对" : " 条") +
                            "）"
                          : single
                            ? "有效成员"
                            : "原始成员"}
                      </caption>
                      <thead>
                        <tr>
                          {value.unit !== "original_society" && (
                            <th>语言记录</th>
                          )}
                          {value.unit !== "original_language" && (
                            <th>社会记录</th>
                          )}
                          {paired && <th>对应关系</th>}
                          {weighted && <th>权重</th>}
                          {denominator && <th>计入分子</th>}
                          <th>观察依据</th>
                        </tr>
                      </thead>
                      <tbody>
                        {value.members.map((row, i) => {
                          const index = value.member_indices?.[i] ?? offset + i;
                          return (
                            <tr data-focus={member === index} key={index}>
                              {value.unit !== "original_society" && (
                                <td title={String(row.language_key)}>
                                  {String(
                                    row.language_name || row.language_key,
                                  )}
                                </td>
                              )}
                              {value.unit !== "original_language" && (
                                <td title={String(row.society_key)}>
                                  {String(row.society_name || row.society_key)}
                                </td>
                              )}
                              {paired && (
                                <td>
                                  {correspondence(
                                    String(row.qualification ?? "—"),
                                  )}
                                </td>
                              )}
                              {weighted && (
                                <td>{formatNumber(Number(row.weight))}</td>
                              )}
                              {denominator && (
                                <td>
                                  {value.in_cell?.[i] ? (
                                    <strong>是</strong>
                                  ) : (
                                    "否"
                                  )}
                                </td>
                              )}
                              <td>
                                <TraceButton
                                  research={research}
                                  label="查看原记录"
                                  target={{
                                    kind: "common_sample",
                                    id: value.sample_ref,
                                    sample_reading: {
                                      weighting,
                                      member_index: index,
                                    },
                                  }}
                                />
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                  {total > 20 && (
                    <nav aria-label="样本成员翻页">
                      <button
                        disabled={!offset}
                        onClick={() => {
                          setMember(null);
                          if (!cell) setMetric(null);
                          setOffset(offset - 20);
                        }}
                      >
                        上一页
                      </button>
                      <span>
                        {offset + 1}–{Math.min(offset + 20, total)} / {total}
                      </span>
                      <button
                        disabled={offset + 20 >= total}
                        onClick={() => {
                          setMember(null);
                          if (!cell) setMetric(null);
                          setOffset(offset + 20);
                        }}
                      >
                        下一页
                      </button>
                    </nav>
                  )}
                </>
              )}
              {value.count === 0 && (
                <p>
                  {single
                    ? "这个范围没有有效成员。"
                    : "这个范围没有共同有效成员。"}
                </p>
              )}
              {!point && attach}
            </>
          )}
        </section>
      </Modal>
    </ModalAssistantContext.Provider>
  );
}
