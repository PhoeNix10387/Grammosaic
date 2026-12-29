import { useState } from "react";
import type { components } from "../../shared/api/generated";
import { formatNumber } from "../../shared/formatNumber";
import { TraceButton } from "../evidence/EvidenceReader";
import { request } from "../../shared/api/client";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { dispatchResearchAttachment } from "../../shared/ResearchElement";
import { ParallelWindow, type EmbeddedSample } from "../evidence/ParallelWindow";
import { ModalAssistantContext } from "../../shared/ModalAssistant";
import { useObjectRead } from "../../shared/useObjectRead";
import { useReaderControls } from "../../shared/readerPlace";
import { SampleDiagnosis } from "./SampleDiagnosis";
import { SampleDesignPanel } from "./SampleDesignPanel";
import { SampleEstimatePanel } from "./SampleEstimatePanel";
import { languageEntries } from "./sampleReasons";
import type { PairingReuse } from "./PairingReview";
import { CommonSampleFormation, type Sample } from "./CommonSampleFormation";
import { correspondence, denominators, proportion, selectedCellTitle } from "./sampleReadings";
import { MemberName, MemberRelationships, type MemberSelection } from "./MemberRelationships";
import "./common-sample.css";

type Reading = components["schemas"]["SampleReading"];

type SampleControls = {
  exact: boolean;
  axes?: string[];
  showRows: boolean;
  weighting: Reading["weighting"];
  cell?: Reading["cell"];
  member?: Reading["member_index"];
  metric?: Reading["metric"];
  denominator: boolean;
  offset: number;
  comparison: Reading | null;
};

export function CommonSampleDialog({
  onReusePairing,
  research,
  sampleRef,
  axes: supplied,
  focus,
  paired: knownPaired,
  scenarioRef,
  designRef,
  startWithPairing,
  startWithFormation = !!scenarioRef || !!designRef,
  embedded,
  close,
}: {
  embedded?: EmbeddedSample;
  onReusePairing?: (ref: PairingReuse) => void;
  research: string;
  sampleRef: string;
  axes?: string[];
  focus?: Reading | null;
  paired?: boolean;
  startWithPairing?: boolean;
  startWithFormation?: boolean;
  scenarioRef?: string;
  designRef?: string;
  close: () => void;
}) {
  const [endpoint, inspect] = useState<MemberSelection>();
  const [otherScope, openScope] = useState<{
    sample_ref: string;
    weighting: Reading["weighting"];
  }>();
  const initialAxes = focus?.axes ?? supplied;
  const [controls, change, savePlace] = useReaderControls<SampleControls>(
    JSON.stringify(["samplePanel", research, sampleRef, supplied, focus, designRef, scenarioRef, knownPaired]),
    {
      exact: false,
      axes: initialAxes,
      showRows: !!embedded?.display?.members || focus?.member_index != null || initialAxes?.length !== 2,
      // An audit counts records. Return to the weighting of the exploration.
      weighting:
        focus?.weighting === "equal_language_within_group" ||
        (knownPaired && (!focus || focus.audit))
          ? "equal_language"
          : (focus?.weighting ?? "members"),
      cell: focus?.cell,
      member: focus?.member_index,
      metric: focus?.metric,
      denominator: embedded?.display?.members === "denominator",
      offset: embedded?.display?.offset ?? Math.floor((focus?.member_index ?? 0) / 20) * 20,
      comparison: focus?.estimate ? focus : null,
    },
    // A direct citation or a request to inspect formation determines its own scope.
    !!embedded || (!focus && !startWithPairing && !startWithFormation),
  );
  const { exact, axes, showRows, weighting, cell, member, metric, denominator, offset, comparison } = controls;
  const selected = cell ? proportion(metric) : undefined;
  const showMembers = (open: boolean, whole = false) =>
    change({ showRows: open, denominator: whole, member: null, offset: 0 });
  const clearPosition = () => {
    change({ cell: null, metric: null });
    showMembers(showRows);
  };
  const closeComparison = () => {
    // Reloading an open comparison resumes it. After an explicit close, "查看原表"
    // opens that table; the event and groups are still there under "比较两组".
    savePlace({ ...controls, comparison: null });
    close();
  };
  const [auditOpen, openAudit] = useState(!!focus?.audit);
  const [showFormation, setShowFormation] = useState(startWithFormation);
  const table = axes?.length === 2 && !showRows;
  const body = JSON.stringify({
    sample_ref: sampleRef,
    ...(focus?.design && !focus.estimate && { design: focus.design }),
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
      readOnly: true,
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
  const title = scenarioRef
    ? (showFormation ? "配对方案与原样本" : "原样本")
    : single ? "单项样本" : "共同样本";
  const compareLabel = scenarioRef ? "在原样本中比较两组" : "比较两组";
  const tableLabel = scenarioRef ? "查看原样本交叉分布" : "返回交叉分布";
  const membersLabel = scenarioRef ? "查看原样本成员" : "返回成员";
  const formationLabel = scenarioRef ? "返回配对方案" : "查看样本形成";
  const paired = knownPaired ?? value?.unit === "language_society_pair";
  const joint = value && !value.match_filter && !focus?.design
    ? value.formation?.stages.find(stage => stage.stage === "joint_usable")
    : undefined;
  const part: Reading = {
    weighting,
    ...(focus?.design && { design: focus.design }),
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
        if (value && reference) {
          close();
          dispatchResearchAttachment({
            researchId: research,
            references: [reference],
            selectionLabel: selectedCellTitle(value, part),
          });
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
  if (comparison)
    return (
      <ModalAssistantContext.Provider value={null}>
        <ParallelWindow
          key="comparison"
          research={research}
          embedded={embedded}
          title={compareLabel}
          close={closeComparison}
        >
          <ReadFeedback label={title} {...read} />
          {value && (
            <SampleEstimatePanel
              research={research}
              sample={value}
              initial={comparison}
              initialOffset={focus?.estimate ? embedded?.display?.offset : undefined}
              designRef={designRef}
              back={() => change({ comparison: null })}
              close={closeComparison}
            />
          )}
        </ParallelWindow>
      </ModalAssistantContext.Provider>
    );
  if (auditOpen)
    return (
      <ModalAssistantContext.Provider value={null}>
        <ParallelWindow
          key="audit"
          research={research}
          embedded={embedded}
          title={scenarioRef ? "核查原样本" : "核查样本"}
          close={close}
        >
          <SampleDiagnosis
            research={research}
            sampleRef={sampleRef}
            initial={focus?.audit}
            initialOffset={focus?.audit ? embedded?.display?.offset : undefined}
            back={() => openAudit(false)}
            close={close}
          />
        </ParallelWindow>
      </ModalAssistantContext.Provider>
    );
  if (otherScope)
    return (
      <CommonSampleDialog
        research={research}
        sampleRef={otherScope.sample_ref}
        focus={{ weighting: otherScope.weighting }}
        embedded={embedded}
        close={() => openScope(undefined)}
      />
    );
  return (
    <ModalAssistantContext.Provider value={null}>
      <ParallelWindow
        research={research}
        embedded={embedded}
        title={title}
        close={close}
        reference={showFormation ? undefined : reference}
        display={showRows ? {
          offset,
          ...(cell && { members: denominator ? "denominator" : "numerator" }),
        } : undefined}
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
                      change({ exact: e.target.value === "exact" });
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
                {scenarioRef ? "原样本计数方式" : "计数方式"}
                <select
                  value={weighting}
                  onChange={(event) =>
                    change({ weighting: event.target.value === "equal_language" ? "equal_language" : "members" })
                  }
                >
                  <option value="members">每对等权</option>
                  <option value="equal_language">按语言条目等权</option>
                </select>
              </label>
            )}
            {!showFormation && canTabulate && !cell && (
              <button
                className="text-button"
                onClick={() => {
                  change({
                    axes: axes?.length === 2 ? axes : categories.map(([key]) => key),
                    metric: null,
                  });
                  showMembers(!showRows);
                }}
              >
                {showRows ? "看交叉分布" : "查看成员"}
              </button>
            )}
            {value && !single && categories.length > 0 && (
              <button
                className="text-button"
                onClick={() =>
                  change({ comparison: { ...part, design: focus?.design } })
                }
              >
                {compareLabel}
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
                {scenarioRef ? "核查原样本缺口与分布" : "核查缺口与分布"}
              </button>
            )}
            {value && (
              <button
                className="text-button"
                onClick={() => setShowFormation(!showFormation)}
              >
                {showFormation ? (table ? tableLabel : membersLabel) : formationLabel}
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
              startWithPairing={startWithPairing}
              onReusePairing={onReusePairing}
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
                    涉及 {languageEntries(value.language_count, joint?.language_object_levels)}、{value.society_count}{" "}
                    个社会{value.match_filter ? "，仅精确匹配" : ""}
                  </small>
                )}
              </p>
              {weighted && (
                <p className="sample-weighted">
                  同一语言侧对象的所有配对平分一份权重。以下比例按权重计算，总权重为{" "}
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
                          change({ metric: rate.metric, offset: 0 });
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
                      {value.columns[cells.axes[1]].name}
                      {"　"}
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
                                      change({ cell: [row, col], metric: null, offset: 0 });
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
                                  <MemberName sample={value} row={row} side="language" inspect={inspect} />
                                </td>
                              )}
                              {value.unit !== "original_language" && (
                                <td title={String(row.society_key)}>
                                  <MemberName sample={value} row={row} side="society" inspect={inspect} />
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
                          change({ member: null, metric: cell ? metric : null, offset: offset - 20 });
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
                          change({ member: null, metric: cell ? metric : null, offset: offset + 20 });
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
      </ParallelWindow>
      {endpoint && endpoint.sampleRef === value?.sample_ref && (
        <MemberRelationships research={research} selection={endpoint} close={() => inspect(undefined)} />
      )}
    </ModalAssistantContext.Provider>
  );
}
