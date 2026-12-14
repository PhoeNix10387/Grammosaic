import { interpretationMeaningLabels } from "../samples/MeasurementInterpretation";
import { formatNumber } from "../../shared/formatNumber";
import {
  ScientificValue,
  ScientificFields,
  ScientificTable,
} from "./ScientificTable";
import { useEffect, useRef, useState } from "react";
import type { components } from "../../shared/api/generated";
import type { ResearchContinuity } from "../../shared/api/continuity";
import type { Study } from "../../shared/study";
import { ContinuityControls } from "../analysis/ContinuityControls";
import {
  relationshipApi,
  type RelationshipLocation,
} from "../../shared/api/relationships";
import { Modal } from "../../shared/Modal";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useRelationshipRead } from "../analysis/useRelationships";

export type RelationshipReadingTarget =
  | { kind: "measurement"; variable: string }
  | { kind: "contributions" }
  | { kind: "location"; location: RelationshipLocation };

export type RelationshipFocus = components["schemas"]["RelationshipFocus"];
export type RelationshipPosition =
  components["schemas"]["RelationshipPosition"];
export type ReadingContinuityProps = {
  study?: Study;
  focus?: RelationshipFocus;
  position?: RelationshipPosition;
  returnTo?: ResearchContinuity["return_to"];
  restored?: boolean;
  preparation?: components["schemas"]["PreparationOut"];
};

export function sameRelationshipFocus(
  a: RelationshipFocus,
  b: RelationshipFocus,
) {
  return (
    a.analysis_contract === b.analysis_contract &&
    a.analysis_plan === b.analysis_plan &&
    a.analysis_revision === b.analysis_revision &&
    (a.analysis_input_job ?? null) === (b.analysis_input_job ?? null) &&
    (a.analysis_input_id ?? null) === (b.analysis_input_id ?? null) &&
    (a.analysis_result ?? null) === (b.analysis_result ?? null) &&
    (a.analysis_content_result_id ?? null) ===
      (b.analysis_content_result_id ?? null)
  );
}

export function targetFromPosition(
  position?: RelationshipPosition,
): RelationshipReadingTarget | undefined {
  if (position?.mode === "contributions") return { kind: "contributions" };
  if (position?.mode === "measurement" && position.variable_id)
    return { kind: "measurement", variable: position.variable_id };
  if (position?.mode === "location" && position.location)
    return { kind: "location", location: position.location };
}

export function FrozenMeasurementDefinition({
  variable,
  interpretations,
  adoption,
}: {
  variable: Record<string, unknown>;
  interpretations: unknown;
  adoption?: unknown;
}) {
  const record = (value: unknown): Record<string, unknown> =>
    value && typeof value === "object" && !Array.isArray(value)
      ? (value as Record<string, unknown>)
      : {};
  const domain = record(variable.value_domain);
  const actualAdoption = record(adoption);
  const adopted = Array.isArray(interpretations)
    ? interpretations.map(record)
    : [];
  return (
    <>
      <ScientificFields
        rows={[
          ["变量", variable.name],
          ["定义", variable.definition],
          ["观察单位", variable.observation_unit],
          ["来源尺度", domain.declared_scale],
          ["单位", domain.unit],
          ["原类别", domain.categories],
          ["缺失标记", domain.missing_markers],
          ["实际采用范围", actualAdoption.scope],
          ["实际采用表示", actualAdoption.representation],
          ["采用依据", actualAdoption.reason],
        ]}
      />
      <section aria-label="实际采用解释">
        <h4>实际采用解释</h4>
        {adopted.map((interpretation, index) => (
          <details key={index}>
            <summary>{String(interpretation.statement ?? "冻结解释")}</summary>
            <ScientificFields
              rows={[
                ["判断依据", interpretation.basis],
                ["已知信息", interpretation.known_information],
                ["尚未明确", interpretation.unresolved_information],
              ]}
            />
            {Array.isArray(interpretation.category_rules) && (
              <table>
                <thead>
                  <tr>
                    <th>原编码</th>
                    <th>含义</th>
                    <th>依据</th>
                  </tr>
                </thead>
                <tbody>
                  {interpretation.category_rules.map((value, index) => {
                    const rule = record(value);
                    return (
                      <tr key={index}>
                        <td>{JSON.stringify(rule.code)}</td>
                        <td>
                          {interpretationMeaningLabels[
                            String(
                              rule.semantic,
                            ) as keyof typeof interpretationMeaningLabels
                          ] ?? String(rule.semantic)}
                        </td>
                        <td>{String(rule.basis ?? "")}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </details>
        ))}
      </section>
    </>
  );
}

export function RelationshipReading({
  research,
  inputJob,
  inputId,
  resultHandle,
  target,
  close,
  study,
  focus,
  position,
  returnTo,
}: {
  research: string;
  inputJob: string;
  inputId: string;
  resultHandle?: string;
  target: RelationshipReadingTarget;
  close: () => void;
} & ReadingContinuityProps) {
  const restoredPosition =
    position &&
    focus &&
    sameRelationshipFocus(position.focus, focus) &&
    JSON.stringify(targetFromPosition(position)) === JSON.stringify(target)
      ? position
      : undefined;
  const [offset, setOffset] = useState(restoredPosition?.offset ?? 0);
  const limit = restoredPosition?.limit ?? 20;
  const [scroll, setScroll] = useState(restoredPosition?.scroll ?? 0);
  const [returnRequested, setReturnRequested] = useState(false);
  const body = useRef<HTMLDivElement>(null);
  const scrollRestored = useRef(false);
  const originalFocus =
    focus &&
    focus.analysis_input_job === inputJob &&
    focus.analysis_input_id === inputId &&
    (focus.analysis_result ?? undefined) === resultHandle
      ? focus
      : undefined;
  const currentPosition: RelationshipPosition | undefined = originalFocus
    ? {
        kind: "relationship",
        focus: originalFocus,
        mode: target.kind,
        offset,
        limit,
        scope: restoredPosition?.scope ?? null,
        variable_id: target.kind === "measurement" ? target.variable : null,
        location: target.kind === "location" ? target.location : null,
        scroll,
      }
    : undefined;
  const continuity: ResearchContinuity | null = currentPosition
    ? {
        ...study?.context.continuity,
        version: "research-continuity-v1",
        reading: currentPosition,
        return_to: returnTo ?? null,
      }
    : null;
  useEffect(() => {
    const container = body.current?.closest(".modal-body");
    if (!container) return;
    const capture = () => setScroll(container.scrollTop);
    container.addEventListener("scroll", capture);
    return () => container.removeEventListener("scroll", capture);
  }, []);
  const identity = JSON.stringify([
    research,
    inputJob,
    inputId,
    resultHandle,
    target,
    offset,
  ]);
  const read = useRelationshipRead(identity, async (signal) => {
    if (target.kind === "measurement") {
      const value = await relationshipApi.measurement(
        research,
        inputJob,
        inputId,
        target.variable,
        signal,
      );
      if (value.input_id !== inputId || value.variable.id !== target.variable)
        throw new Error("来源定义与冻结输入身份不一致。");
      return { kind: "measurement" as const, value };
    }
    if (target.kind === "location") {
      if (target.location.input_id !== inputId)
        throw new Error("定位不属于此冻结输入。");
      const value = await relationshipApi.location(
        research,
        inputJob,
        target.location,
        resultHandle,
        signal,
      );
      if (
        value.input_id !== inputId ||
        value.location.pointer !== target.location.pointer ||
        value.location.artifact !== target.location.artifact ||
        (value.location.result_id ?? null) !==
          (target.location.result_id ?? null)
      )
        throw new Error("产物定位与冻结身份不一致。");
      return { kind: "location" as const, value };
    }
    const value = await relationshipApi.contributions(
      research,
      inputJob,
      {
        input_id: inputId,
        offset,
        limit,
        scope: restoredPosition?.scope ?? null,
      },
      signal,
    );
    if (
      value.input_id !== inputId ||
      value.offset !== offset ||
      value.limit !== limit
    )
      throw new Error("贡献页与冻结输入身份不一致。");
    return { kind: "contributions" as const, value };
  });
  const page =
    read.value?.kind === "contributions" ? read.value.value : undefined;
  const nextOffset =
    page && offset + page.rows.length < page.total
      ? offset + page.rows.length
      : null;
  useEffect(() => {
    if (!read.value || scrollRestored.current) return;
    const container = body.current?.closest(".modal-body");
    if (container) {
      container.scrollTop = restoredPosition?.scroll ?? 0;
      scrollRestored.current = true;
    }
  }, [read.value, restoredPosition]);
  return (
    <Modal
      className="relationship-reading"
      discussionReference={{
        kind: "input",
        input_job_id: inputJob,
        input_id: inputId,
      }}
      title={
        target.kind === "measurement"
          ? "冻结来源定义与原代码"
          : target.kind === "location"
            ? "冻结产物定位"
            : "纳入分析的样本记录"
      }
      close={() => (study && continuity ? setReturnRequested(true) : close())}
      layout="reading"
      footer={
        <>
          {returnRequested && <p role="status">正在保存阅读位置…</p>}
          {study && continuity && (
            <ContinuityControls
              study={study}
              value={continuity}
              autoSave={returnRequested}
              label={returnRequested ? "保存返回位置并关闭" : "保存阅读位置"}
              onSaved={() => {
                if (returnRequested) close();
              }}
            />
          )}
          {returnRequested && (
            <button onClick={() => setReturnRequested(false)}>继续阅读</button>
          )}
          {target.kind === "contributions" && (
            <>
              <span role="status">
                {!page ? null : page.rows.length
                  ? `第 ${offset + 1}–${offset + page.rows.length} 条，共 ${page.total} 条`
                  : `共 ${page.total} 条`}
              </span>
              <button
                disabled={read.pending || !page || offset === 0}
                onClick={() => setOffset(Math.max(0, offset - limit))}
              >
                上一页
              </button>
              <button
                disabled={read.pending || !page || nextOffset === null}
                onClick={() => nextOffset !== null && setOffset(nextOffset)}
              >
                下一页
              </button>
            </>
          )}
        </>
      }
    >
      <div ref={body}>
        {page && (
          <p>
            {page.coverage?.totals && page.total > page.coverage.totals.languages &&
              `这 ${page.total} 条记录来自 ${page.coverage.totals.languages} 种语言。同一种语言可能对应多个社会。`}
            展开记录可查看取值和原权重。筛选只改变这里显示的记录，不会重算结果。
          </p>
        )}
        <ReadFeedback label="冻结来源" {...read} />
        {read.value?.kind === "measurement" && (
          <>
            <h3>原测量定义与编码</h3>
            <FrozenMeasurementDefinition
              variable={read.value.value.variable}
              interpretations={read.value.value.interpretations}
              adoption={read.value.value.adoption}
            />
          </>
        )}
        {read.value?.kind === "location" && (
          <>
            <ScientificValue value={read.value.value.value} />
          </>
        )}
        {page && (
          <>
            {page.rows.length === 0 && (
              <p>没有符合条件的样本记录。</p>
            )}
            {page.rows.map((row, index) => (
              <details key={`${identity}/${index}`}>
                <summary>
                  {String(
                    row.language_name ??
                      row.language_object_key ??
                      `记录 ${offset + index + 1}`,
                  )}
                  {(row.society_name || row.society_object_key) &&
                    ` · ${row.society_name || row.society_object_key}`}
                </summary>
                <p>
                  本条记录的权重：
                  {row.weight == null ? "未提供" : formatNumber(row.weight)}
                </p>
                <ScientificFields
                  rows={[
                    ["语言", row.language_name],
                    ["社会", row.society_name],
                    ["事件编码", row.y],
                    ["配对社会数", row.n_societies],
                  ]}
                />
                <ScientificTable
                  rows={Object.entries(row.values)}
                  columns={[
                    { label: "变量", value: ([id]) => id },
                    { label: "纳入取值", value: ([, value]) => value },
                  ]}
                />
                <ScientificTable
                  rows={Object.entries(row.original_cells)}
                  columns={[
                    { label: "变量", value: ([id]) => id },
                    {
                      label: "原观察",
                      value: ([, cell]) => <ScientificValue value={cell} />,
                    },
                  ]}
                />
              </details>
            ))}
          </>
        )}
      </div>
    </Modal>
  );
}
