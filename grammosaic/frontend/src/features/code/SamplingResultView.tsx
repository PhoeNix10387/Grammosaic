import { useLayoutEffect, useMemo, useState } from "react";
import { codeApi, type CodeArtifact } from "../../shared/api/code";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import { requestResearchAttachment } from "../../shared/ResearchElement";
import { useObjectRead } from "../../shared/useObjectRead";
import {
  SavedSampleDistribution,
  tableDistributionPath,
} from "../samples/SavedSampleDistribution";
import {
  acceptedDraw,
  drawOutcome,
  inclusionCounts,
  readResampling,
  samplingScale,
  type Draw,
  type ResamplingInference,
  type SamplingPlan,
  type SamplingResult,
} from "./resampling";
import "./sampling-result.css";
import { OriginalRow, readingColumns, summaryHeading } from "./RecordColumns";
import { CsvSessionNotice } from "./CsvSessionNotice";
import { CsvSourceDownload, csvExportPath } from "./CsvSourceDownload";
import type { SampleSource } from "../samples/sampleRecords";

type Props = {
  researchId: string;
  runId: string;
  artifact: CodeArtifact;
  members: CodeArtifact;
  design?: CodeArtifact;
  rowIndices?: number[] | null;
  scheme?: string;
  onReference?: (ref: ResearchObjectReference | null) => void;
};
const format = (n: number) =>
  Number(n.toPrecision(4)).toLocaleString("zh-CN", {
    maximumSignificantDigits: 4,
  });

export function SamplingResultView(props: Props) {
  const { artifact, members, design } = props;
  const read = useObjectRead(
    JSON.stringify([
      artifact.url,
      artifact.sha256,
      members.url,
      members.sha256,
      design?.url,
      design?.sha256,
    ]),
    async (signal) => {
      const [draws, frame, plan] = await Promise.all([
        codeApi.text(artifact.url, signal),
        codeApi.text(members.url, signal),
        design ? codeApi.text(design.url, signal) : undefined,
      ]);
      return readResampling(draws, frame, plan);
    },
  );
  if (read.error)
    return (
      <p role="alert">
        {read.error}{" "}
        <a href={artifact.url} download>
          下载抽样表
        </a>
        <CsvSourceDownload file={artifact} />
        <CsvSessionNotice file={artifact} />
      </p>
    );
  if (!read.value) return <p role="status">正在读取抽样结果…</p>;
  if (props.rowIndices?.some((i) => !read.value?.draws[i]))
    return <p role="alert">原引用中的轮次不在这份抽样表中。</p>;
  if (props.scheme && !read.value.draws.some(d => d.scheme === props.scheme))
    return <p role="alert">找不到这项估计对应的抽样方案。</p>;
  return (
    <SamplingReader
      key={JSON.stringify([props.rowIndices, props.scheme])}
      result={read.value}
      {...props}
    />
  );
}

function SamplingReader({
  result,
  artifact,
  members,
  design,
  researchId,
  runId,
  rowIndices,
  scheme: selectedScheme,
  onReference,
}: Props & { result: SamplingResult }) {
  const draws = useMemo(() => {
    const rows = rowIndices && new Set(rowIndices);
    return result.draws.filter((draw) =>
      (!rows || rows.has(draw.index)) && (!selectedScheme || selectedScheme === draw.scheme));
  }, [result, rowIndices, selectedScheme]);
  const schemes = useMemo(() => {
    const groups = new Map<string, Draw[]>();
    for (const draw of draws) {
      if (!groups.has(draw.scheme)) groups.set(draw.scheme, []);
      groups.get(draw.scheme)!.push(draw);
    }
    return groups;
  }, [draws]);
  const scale = useMemo(
    () => samplingScale(draws, [result.baseline, result.neutral]),
    [draws, result],
  );
  const distributions = useMemo(
    () =>
      Array.from(schemes, ([scheme, series]) => {
        const counts = Array<number>(scale?.bins ?? 0).fill(0);
        const outcomes = { infeasible: 0, rejected: 0, not_estimable: 0 };
        let failed = 0,
          above = 0,
          below = 0,
          equal = 0;
        for (const d of series) {
          if (d.state !== "estimated") {
            outcomes[d.state]++;
            failed++;
          } else if (scale && d.estimate !== null) {
            counts[scale.bin(d.estimate)]++;
            if (result.neutral !== null) {
              if (d.estimate > result.neutral) above++;
              else if (d.estimate < result.neutral) below++;
              else equal++;
            }
          }
        }
        const n = series.length - failed;
        const mean = n
          ? series.reduce((sum, d) => sum + (d.estimate ?? 0) / n, 0)
          : null;
        return {
          scheme,
          series,
          counts,
          outcomes,
          failed,
          above,
          below,
          equal,
          mean,
        };
      }),
    [schemes, scale, result.neutral],
  );
  const top = distributions.reduce(
    (max, { counts, series, failed }) =>
      Math.max(
        max,
        ...counts.map((n) => n / Math.max(1, series.length - failed)),
      ),
    0,
  );
  const [filter, setFilter] = useState<{
    scheme: string;
    bin?: number;
    failed?: Exclude<Draw["state"], "estimated">;
  }>({ scheme: draws[0]?.scheme ?? "" });
  const [explicit, setExplicit] = useState(Boolean(rowIndices?.length));
  const [chosen, setChosen] = useState<number>();
  const [mapOpen, setMapOpen] = useState(false);
  const [detail, setDetail] = useState<"members" | "frequency" | null>(null);
  const subset = (schemes.get(filter.scheme) ?? []).filter((d) =>
    filter.failed
      ? d.state === filter.failed
      : filter.bin === undefined ||
        (d.estimate !== null && scale?.bin(d.estimate) === filter.bin),
  );
  const current = subset.find((d) => d.index === chosen) ?? subset[0];
  function select(next: typeof filter) {
    if (next.scheme === filter.scheme && next.bin === filter.bin && next.failed === filter.failed) return;
    setFilter(next);
    setExplicit(false);
    setChosen(undefined);
    setMapOpen(false);
    setDetail(null);
  }
  const drawRef = current
    ? {
        kind: "code" as const,
        run_id: runId,
        artifact_name: artifact.name,
        row_indices: [current.index],
      }
    : null;
  useLayoutEffect(() => {
    if (!mapOpen) onReference?.(explicit ? drawRef : null);
  }, [mapOpen, explicit, current?.index, artifact.name, runId]);
  if (!current) return <p role="status">所选范围内没有保存的抽样轮次。</p>;
  const memberRows = Array.from(new Set(current.members));
  const plan = result.plans.get(filter.scheme);
  const sharedRounds = rowIndices?.length ? 0 : result.sharedRounds;
  const geo = result.fields.indexOf("glottocode");
  const canMap = memberRows.some((i) => result.frame[i][geo]?.trim());
  const fullScope =
    !rowIndices?.length && filter.bin === undefined && !filter.failed;
  if (mapOpen)
    return (
      <SavedSampleDistribution
        path={tableDistributionPath(researchId, runId, members.name)}
        source={{ researchId, runId, name: members.name }}
        origin="结果"
        title={result.quantity}
        scopeLabel={current.scheme + " / 第 " + current.label + " 轮"}
        rows={memberRows}
        back={() => setMapOpen(false)}
        onReference={onReference}
        contextReference={drawRef ?? undefined}
      />
    );
  const references = [
    { value: result.baseline, label: "原样本", className: "baseline" },
    { value: result.neutral, label: "比较参照", className: "neutral" },
  ];
  return (
    <section className="sampling-result" aria-label="抽样结果">
      <header>
        <h3>{result.quantity}</h3>
        <p>
          {sharedRounds && schemes.size > 1 ? `${schemes.size} 项估计共用 ${sharedRounds} 轮语言重抽`
            : `${schemes.size} 组结果，共 ${draws.length} 条抽样记录`}
          {references
            .filter((r) => r.value !== null)
            .map((r) => (
              <span className={r.className} key={r.className}>
                {r.label} {format(r.value!)}
              </span>
            ))}
        </p>
        {scale && top > 0 && (
          <p className="sampling-help">
            横向为估计值。柱高和均值只计入有估计的轮次，最高一柱占{" "}
            {format(top * 100)}%。选一根柱可查看对应轮次。
          </p>
        )}
      </header>
      {distributions.map(
        ({
          scheme,
          series,
          counts,
          outcomes,
          failed,
          above,
          below,
          equal,
          mean,
        }) => {
          const design = result.plans.get(scheme);
          return (
            <article
              key={scheme}
              className="sampling-scheme"
              data-current={filter.scheme === scheme}
            >
              <div className="sampling-scheme-title">
                <button
                  aria-pressed={
                    filter.scheme === scheme &&
                    filter.bin === undefined &&
                    !filter.failed
                  }
                  onClick={() => select({ scheme })}
                >
                  {scheme}
                </button>
                <span>
                  {design &&
                  !rowIndices?.length &&
                  design.design.repeats !== series.length
                    ? "计划 " + design.design.repeats + " 轮，"
                    : ""}
                    {series.length - failed} / {series.length} 次得到估计
                </span>
                {mean !== null && (
                  <strong className="sampling-mean">
                    抽样均值 {format(mean)}
                  </strong>
                )}
                {(Object.keys(outcomes) as Array<keyof typeof outcomes>).map(
                  (key) =>
                    outcomes[key] > 0 && (
                      <button
                        key={key}
                        aria-pressed={
                          filter.scheme === scheme && filter.failed === key
                        }
                        onClick={() => select({ scheme, failed: key })}
                      >
                        {outcomes[key]} 次{drawOutcome[key]}，查看原因
                      </button>
                    ),
                )}
                {result.neutral !== null && failed < series.length && (
                  <span>
                    {above} 轮高于参照，{below} 轮低于参照
                    {equal ? `，${equal} 轮相等` : ""}
                  </span>
                )}
              </div>
              {design && <p className="sampling-target">{design.target}</p>}
              {!rowIndices?.length && design?.design.inference && (
                <InferenceReading info={design.design.inference} />
              )}
              {scale && failed < series.length && (
                <>
                  <div
                    className="sampling-bins"
                    aria-label={scheme + "的结果分布"}
                  >
                    {counts.map((count, bin) => {
                      const start =
                        scale.lo + ((scale.hi - scale.lo) * bin) / scale.bins;
                      const end =
                        scale.lo +
                        ((scale.hi - scale.lo) * (bin + 1)) / scale.bins;
                      const label =
                        format(start) +
                        " 至 " +
                        format(end) +
                        "，" +
                        count +
                        " 轮";
                      return (
                        <button
                          key={bin}
                          title={label}
                          aria-label={label}
                          disabled={!count}
                          aria-pressed={
                            filter.scheme === scheme && filter.bin === bin
                          }
                          onClick={() => select({ scheme, bin })}
                        >
                          <i
                            style={{
                              height:
                                (100 * count) /
                                  (top * (series.length - failed)) +
                                "%",
                            }}
                          />
                        </button>
                      );
                    })}
                    {references.map(
                      (r) =>
                        r.value !== null && (
                          <i
                            aria-hidden="true"
                            key={r.className}
                            className={"sampling-marker " + r.className}
                            style={{
                              left: 100 * scale.position(r.value) + "%",
                            }}
                          />
                        ),
                    )}
                  </div>
                  <div className="sampling-axis">
                    <span>{format(scale.lo)}</span>
                    <span>{format((scale.lo + scale.hi) / 2)}</span>
                    <span>{format(scale.hi)}</span>
                  </div>
                </>
              )}
            </article>
          );
        },
      )}
      <section className="sampling-detail" aria-label="所选抽样轮次">
        <h4>
          {filter.scheme}
          {filter.bin !== undefined || filter.failed ? (
            <small>选中 {subset.length} 次尝试</small>
          ) : null}
        </h4>
        {plan && <PlanSummary plan={plan} />}
        <div className="sampling-controls">
          {subset.length > 25 && (
            <DrawJump
              key={JSON.stringify(filter)}
              draws={subset}
              choose={(d) => {
                setExplicit(true);
                setChosen(d.index);
              }}
            />
          )}
          <label>
            查看轮次{" "}
            <select
              value={current.index}
              onChange={(e) => {
                setExplicit(true);
                setChosen(Number(e.target.value));
              }}
            >
              {subset.map((d) => (
                <option key={d.index} value={d.index}>
                  {d.label.includes("（")
                    ? "第 " + d.label.replace("（", " 轮（")
                    : "第 " + d.label + " 轮"}
                </option>
              ))}
            </select>
          </label>
          <strong>
            {current.estimate === null
              ? drawOutcome[current.state]
              : "估计值 " + format(current.estimate)}
          </strong>
          {current.members.length > 0 && (
            <span>
              {memberRows.length} 条不同记录
              {current.members.length !== memberRows.length &&
                "，共抽中 " + current.members.length + " 次"}
            </span>
          )}
        </div>
        {current.reason && <p>{explain(current.reason)}</p>}
        <div className="sampling-actions">
          <button
            onClick={() =>
              drawRef && requestResearchAttachment(researchId, drawRef)
            }
          >
            讨论本轮
          </button>
          <button
            aria-expanded={detail === "frequency"}
            onClick={() =>
              setDetail(detail === "frequency" ? null : "frequency")
            }
          >
            成员入样频率
          </button>
          {memberRows.length > 0 && (
            <button
              aria-expanded={detail === "members"}
              onClick={() => setDetail(detail === "members" ? null : "members")}
            >
              本轮成员名单
            </button>
          )}
          {canMap && (
            <button onClick={() => setMapOpen(true)}>
              查看 {memberRows.length} 条成员记录的地图与谱系
            </button>
          )}
        </div>
        {detail === "members" && (
          <DrawMembers
            source={{ researchId, runId, name: members.name }}
            result={result}
            current={current}
            attach={(index) => {
              if (drawRef)
                requestResearchAttachment(
                  researchId,
                  {
                    kind: "code",
                    run_id: runId,
                    artifact_name: members.name,
                    row_indices: [index],
                  },
                  drawRef,
                );
            }}
          />
        )}
        {detail === "frequency" &&
          (plan ? (
            <PlanFrequencies
              key={plan.scheme}
              draws={subset}
              result={result}
              plan={plan}
              fullScope={fullScope}
              attach={(rows) =>
                requestResearchAttachment(researchId, {
                  kind: "code",
                  run_id: runId,
                  artifact_name: members.name,
                  row_indices: rows,
                })
              }
            />
          ) : (
            <FrequencyTable draws={subset} result={result} />
          ))}
      </section>
      <footer>
        <a href={artifact.url} download>
          下载各轮结果
        </a>
        <a href={members.url} download>
          下载成员表
        </a>
        {design && (
          <a href={design.url} download>
            下载抽样设计及机会
          </a>
        )}
        {(csvExportPath(artifact) || csvExportPath(members)) && (
          <details className="sampling-source-download" onKeyDown={event => {
            if (event.key !== "Escape" || !event.currentTarget.open) return;
            event.preventDefault();
            event.stopPropagation();
            event.currentTarget.open = false;
            event.currentTarget.querySelector("summary")?.focus();
          }}>
            <summary>连同来源下载</summary>
            <div>
              <CsvSourceDownload file={artifact} label="各轮结果和来源" />
              <CsvSourceDownload file={members} label="成员表和来源" />
            </div>
          </details>
        )}
        <CsvSessionNotice files={{ 各轮结果: artifact, 成员表: members }} />
      </footer>
    </section>
  );
}

function DrawJump({
  draws,
  choose,
}: {
  draws: Draw[];
  choose: (draw: Draw) => void;
}) {
  const [error, setError] = useState(false);
  return (
    <form
      className="sampling-jump"
      onSubmit={(e) => {
        e.preventDefault();
        const label = String(new FormData(e.currentTarget).get("round")).trim();
        const draw = draws.find(
          (d) => d.label === label || d.label.startsWith(label + "（"),
        );
        setError(!draw);
        if (draw) choose(draw);
      }}
    >
      <input
        type="search"
        name="round"
        placeholder="轮次编号"
        aria-label="定位抽样轮次"
        required
        onChange={() => setError(false)}
      />
      <button>前往</button>
      {error && <span role="alert">所选范围内没有此轮。</span>}
    </form>
  );
}

function DrawMembers({
  source,
  current,
  result,
  attach,
}: {
  source: SampleSource;
  current: Draw;
  result: SamplingResult;
  attach: (i: number) => void;
}) {
  const [term, setTerm] = useState("");
  const query = term.trim().toLocaleLowerCase();
  const [all, setAll] = useState(false);
  const paired = result.plans.get(current.scheme)?.design.inference;
  const preview = paired ? contributionColumns(result.fields, paired.endpoint)
    : readingColumns(result.fields, result.frame, current.members);
  const columns = (!all && preview) || result.fields.map((_, i) => i);
  const positions = useMemo(() => {
    const byRecord = new Map<number, number[]>();
    current.members.forEach((row, position) => {
      const previous = byRecord.get(row);
      if (previous) previous.push(position + 1);
      else byRecord.set(row, [position + 1]);
    });
    return byRecord;
  }, [current.members]);
  const repeated = positions.size < current.members.length;
  const unique = Array.from(positions.keys());
  const rows = query
    ? unique.filter(
        (i) =>
          result.frame[i].some((cell) =>
            cell.toLocaleLowerCase().includes(query),
          ) || String(i + 1) === query,
      )
    : unique;
  const count = rows.reduce((n, i) => n + positions.get(i)!.length, 0);
  return (
    <div className="sampling-inclusion sampling-members">
      <div className="sampling-controls">
        <input
          type="search"
          value={term}
          aria-label="查找本轮成员"
          placeholder="名称、编码或原表行号"
          onChange={(e) => setTerm(e.target.value)}
        />
        <span role="status">
          {query ? "找到 " : ""}{rows.length} 条原记录
          {repeated && `，共抽中 ${count} 次`}
        </span>
        {preview && (
          <button type="button" onClick={() => setAll(!all)}>
            {all ? "只看主要列" : "查看全部 " + result.fields.length + " 列"}
          </button>
        )}
      </div>
      {repeated && <p>按首次抽中的顺序排列。展开次数可查每次在本轮记录中的位置。</p>}
      <div className="sampling-frequency" key={JSON.stringify([current.index, query])}>
        <table aria-label="本轮成员名单">
          <thead>
            <tr>
              <th>原表记录</th>
              {repeated && <th>抽中次数</th>}
              {columns.map((i) => (
                <th key={i}>
                  {all ? result.fields[i] : summaryHeading(result.fields[i], result.fields)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((index) => (
              <tr key={index}>
                <td>
                  <button
                    onClick={() => attach(index)}
                    aria-label={"引用第 " + (index + 1) + " 行和本轮抽样"}
                  >
                    {index + 1}　引用
                  </button>
                  <OriginalRow
                    source={source}
                    index={index}
                    row={result.frame[index]}
                    columns={result.fields}
                  />
                </td>
                {repeated && <td><details>
                  <summary aria-label={`原表第 ${index + 1} 行抽中 ${positions.get(index)!.length} 次`}>
                    {positions.get(index)!.length} 次
                  </summary>
                  {positions.get(index)!.join("、")}
                </details></td>}
                {columns.map((j) => (
                  <td key={j} title={result.frame[index][j]}>
                    {!all && paired && ["baseline_weight", "alternative_weight"].includes(result.fields[j])
                      && result.frame[index][j] ? format(Number(result.frame[index][j])) : result.frame[index][j]}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function contributionColumns(fields: string[], endpoint: ResamplingInference["endpoint"]) {
  const columns = ["language_name", "society_name"].some(k => fields.includes(k))
    ? [fields.includes("language_name") ? "language_name" : "language_id",
       fields.includes("society_name") ? "society_name" : "unit_key"]
    : ["language_id", "unit_key"];
  for (const variant of endpoint === "delta" ? ["baseline", "alternative"] : [endpoint]) {
    for (const key of ["group", "value", "weight"]) columns.push(variant + "_" + key);
  }
  return columns.map(k => fields.indexOf(k)).filter(i => i >= 0);
}

function FrequencyTable({
  draws,
  result,
}: {
  draws: Draw[];
  result: SamplingResult;
}) {
  const accepted = draws.filter(acceptedDraw);
  const counts = inclusionCounts(accepted, result.frame.length);
  const labels = [
    ["language_name", "language", "glottocode", "language_id"],
    ["society_name", "society"],
  ].map(keys => keys.map(k => result.fields.indexOf(k)).find(i => i >= 0))
    .filter((i): i is number => i !== undefined);
  return (
    <div className="sampling-frequency">
      {!accepted.length ? (
        <p>所选尝试都未取得符合条件的样本，无法计算成员入样频率。</p>
      ) : (
        <>
          <p>
            分母为当前选中的 {accepted.length}{" "}
            轮有效抽样，同一原表记录每轮最多计一次。已取样但无法估计的轮次也计入。
          </p>
          <table>
            <thead>
              <tr>
                <th>成员记录</th>
                <th>入样轮数</th>
                <th>入样比例</th>
              </tr>
            </thead>
            <tbody>
              {counts
                .map((count, i) => ({ count, i }))
                .sort((a, b) => b.count - a.count)
                .map(({ count, i }) => (
                  <tr key={i}>
                    <td>
                      {labels.map(col => result.frame[i][col]).filter(Boolean).join(" / ")} <small>#{i + 1}</small>
                    </td>
                    <td>{count}</td>
                    <td>{format((count / accepted.length) * 100)}%</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </>
      )}
    </div>
  );
}

function InferenceReading({ info }: { info: ResamplingInference }) {
  const support = Object.entries(info.support);
  const overlap = support.flatMap(([key, {shared_languages: count}]) =>
    count == null ? [] : [{name: key === "baseline" ? "原方案" : "对照方案", count}]);
  const notes = support.map(([key, { weight_scope: scope }]) => {
    if (!scope || scope.input_rows === scope.contributing_rows) return null;
    const other = scope.excluded.other_group;
    const shared = other?.shared_languages;
    return {
      scheme: key === "baseline" ? "原方案" : "对照方案",
      text: `输入 ${scope.input_rows} 条，${scope.contributing_rows} 条用于估计，沿用输入时的权重。` +
        (shared ? `其中 ${shared} 种语言在比较的两组以外也有记录。` : ""),
    };
  }).filter(n => n != null);
  const messages = {
    percentile: info.interval && `${format(100 * info.confidence_level)}% 重抽区间为 ${format(info.interval[0])} 至 ${format(info.interval[1])}。`,
    identity: "两个方案的估计输入完全相同，相减必为零。",
    insufficient_independent_units: "至少一侧不足两种语言，无法用重抽估计语言间的波动。",
    collapsed_percentiles: "重抽的两个百分位重合，不能据此断定总体差异没有波动。",
    insufficient_estimable_replicates: "能估计的轮次不足两轮，无法给出重抽区间。",
  };
  return (
    <div className="sampling-inference">
      <p>
        {info.observed != null && <strong>原记录估计 {format(info.observed)}。</strong>}
        {info.reference_mode === "fixed" && "固定实测参照值，仅重抽比较组。"}
        {messages[info.interpretation]}
      </p>
      <details>
        <summary>查看各组的语言数与权重</summary>
        <div className="sampling-frequency">
          <table aria-label="重抽前各组的记录和语言">
            <thead><tr>
              <th>方案</th><th>分组</th><th>记录数</th><th>原始观测数</th>
              <th>语言数</th><th>权重分母</th><th>单一语言最大占比</th>
            </tr></thead>
            <tbody>
              {support.flatMap(([key, support]) =>
                support.arms.map((arm, i) => (
                  <tr key={key + i}>
                    <th scope="row">{key === "baseline" ? "原方案" : "对照方案"}</th>
                    <td>{arm.group == null ? "全部" : <>{i === 0 ? "参照" : "比较"} {String(arm.group)}{arm.fixed && "（固定）"}</>}</td>
                    <td>{arm.contributing_rows}</td>
                    <td>{arm.observations ?? "未知"}</td>
                    <td>{arm.languages}{arm.unknown_language_rows > 0 && `，另有 ${arm.unknown_language_rows} 条未识别`}</td>
                    <td title={arm.weight_denominator?.toString()}>
                      {arm.weight_denominator == null ? "未知" : format(arm.weight_denominator)}
                    </td>
                    <td>{arm.largest_language_share == null ? "未知" : format(100 * arm.largest_language_share) + "%"}</td>
                  </tr>
                )))}
            </tbody>
          </table>
        </div>
        {notes.length === 2 && notes[0].text === notes[1].text ?
          <p>两种方案均{notes[0].text}</p> :
          notes.map(note => <p key={note.scheme}>{note.scheme}{note.text}</p>)}
        {overlap.length > 0 && <p>{overlap.length === 2 && overlap[0].count === overlap[1].count
          ? `两种方案中均有 ${overlap[0].count} 种语言同时出现在两组。`
          : overlap.map(x => `${x.name}有 ${x.count} 种语言同时出现在两组。`).join("")}</p>}
      </details>
    </div>
  );
}

function explain(reason: string) {
  const armFailure = /^(baseline|alternative|delta)\.(sample|reference|comparison|reference\+comparison|nonfinite)$/;
  const parts = reason.split("|");
  if (parts.every(part => armFailure.test(part))) {
    return parts.map(part => {
      const [, endpoint, code] = armFailure.exec(part)!;
      const label = endpoint === "baseline" ? "原方案" : endpoint === "alternative" ? "对照方案" : "方案差";
      if (code === "nonfinite") return label + "无法得到有限估计值。";
      const group = code === "reference" ? "的参照组" : code === "comparison" ? "的比较组"
        : code === "reference+comparison" ? "的两个组都" : "";
      return label + group + "没有可用于估计的记录。";
    }).join("");
  }
  return reason
    .replaceAll("empty_stratum", "指定的组没有候选记录")
    .replaceAll("too_few_units", "组内可抽取的对象少于指定数量")
    .replaceAll("empty_allocation", "没有给任何组分配名额")
    .replaceAll("insufficient_support", "本轮缺少比较所需的记录")
    .replaceAll("not_estimable", "本轮缺少估计所需的资料");
}

function PlanSummary({ plan }: { plan: SamplingPlan }) {
  const { design, summary } = plan;
  const supplements = design.allocation.reduce(
    (sum, c) => sum + c.supplements,
    0,
  );
  return (
    <details className="sampling-plan">
      <summary>
        <span>查看完整抽样设计</span>
        <span>
          {summary.units.toLocaleString("zh-CN")} {design.inference ? "种语言" : "个对象"}，{summary.strata} 个抽样层
        </span>
        <span>
          {design.constraint && "额外筛选前，"}
          {summary.mandatory_in_proposal} 个每轮必选，
          {summary.zero_chance_in_proposal} 个没有机会入样
        </span>
      </summary>
      <p>
        计划抽取 {design.repeats} 轮，
        {design.replacement ? "放回抽取" : "不放回抽取"}，随机种子为{" "}
        {design.seed}。
        {design.shortfall === "census" ? "组内对象不足时全部纳入。" : null}
        {supplements > 0
          ? "组内对象不足时全部纳入，再放回补抽 " + supplements + " 次。"
          : null}
        {design.constraint && (
          <>
            每轮还需满足“{design.constraint}”，最多尝试 {design.max_attempts}{" "}
            次。额外条件会改变入样机会。
          </>
        )}
      </p>
      <p>
        {summary.attempts} 次尝试中有 {summary.rejected} 次不满足条件。最终{" "}
        {summary.accepted} 轮取得样本，其中 {summary.not_estimable} 轮无法估计。
        {summary.without_sample > 0 && (
          <>还有 {summary.without_sample} 轮未取得样本。</>
        )}
      </p>
      <div className="sampling-frequency">
        <table aria-label="分组与名额">
          <thead>
            <tr>
              <th>组别</th>
              <th>可选对象</th>
              <th>目标名额</th>
              <th>按规则分配</th>
              <th>处理</th>
            </tr>
          </thead>
          <tbody>
            {design.allocation.map((c) => (
              <tr key={JSON.stringify(c.stratum)}>
                <td>{c.stratum.join(" / ") || "全部"}</td>
                <td>{c.population}</td>
                <td>{c.requested}</td>
                <td>{c.allocated}</td>
                <td>
                  {c.problem
                    ? explain(c.problem)
                    : c.supplements
                      ? "补抽 " + c.supplements + " 次"
                      : c.allocated < c.requested
                        ? "全部纳入"
                        : c.requested
                          ? "按名额抽取"
                          : "本组不抽取"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

function PlanFrequencies({
  result,
  plan,
  draws,
  fullScope,
  attach,
}: {
  result: SamplingResult;
  plan: SamplingPlan;
  draws: Draw[];
  fullScope: boolean;
  attach: (rows: number[]) => void;
}) {
  const [term, setTerm] = useState("");
  const [show, setShow] = useState("all");
  const selected = draws.filter(acceptedDraw);
  const counts = inclusionCounts(selected, result.frame.length);
  const unit = plan.design.unit;
  const fields = plan.design.inference || ["language", "language_id", "glottocode"].includes(unit ?? "")
    ? ["language_name", "language"]
    : unit === "society_id" || unit === "society"
      ? ["society_name", "society"]
      : unit ? [unit + "_name"] : ["language"];
  const labelColumns = fields.map(k => result.fields.indexOf(k)).filter(i => i >= 0);
  const rows = plan.units
    .map((u) => ({
      ...u,
      name: labelColumns.map(i => result.frame[u.rows[0]][i]).find(Boolean) || u.unit,
      count: counts[u.rows[0]],
    }))
    .filter((u) => {
      if (
        show === "possible" &&
        !(u.proposal_status === "variable" && u.count === 0)
      )
        return false;
      if (show !== "all" && show !== "possible" && u.proposal_status !== show)
        return false;
      const pattern = term.trim().toLowerCase();
      return (
        !pattern ||
        [u.name, u.unit, ...u.stratum].some((v) =>
          v.toLowerCase().includes(pattern),
        )
      );
    })
    .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name, "zh-CN"));
  return (
    <div className="sampling-inclusion">
      <p>
        {fullScope ? "全部" : "当前选中的"} {selected.length}{" "}
        轮取得样本，重复抽到同一对象的轮次只计一次。
        {plan.design.constraint
          ? "机会一栏按增加条件前计算。实际入样次数只统计满足条件的样本。"
          : "设计机会表示一轮中至少抽到一次的概率。"}
        {!fullScope && "本次只查看了部分轮次，频率不代表完整抽样设计。"}
      </p>
      {plan.design.constraint && (
        <p>
          额外条件会改变最终机会。即使筛选前有机会，也可能在条件下永远无法入样。
        </p>
      )}
      <div className="sampling-controls">
        <input
          type="search"
          aria-label="查找对象或组别"
          placeholder="查找对象或组别"
          value={term}
          onChange={(e) => setTerm(e.target.value)}
        />
        <select
          aria-label="按入样机会筛选"
          value={show}
          onChange={(e) => setShow(e.target.value)}
        >
          <option value="all">全部对象</option>
          <option value="mandatory">
            {plan.design.constraint ? "筛选前必选" : "每轮必选"}
          </option>
          <option value="excluded">设计中排除</option>
          <option value="possible">
            {plan.design.constraint ? "筛选前有机会但未入样" : "有机会但未抽到"}
          </option>
        </select>
        <span>{rows.length.toLocaleString("zh-CN")} 个对象</span>
        {rows.length > 0 && (
          <button onClick={() => attach(rows.flatMap((u) => u.rows))}>
            引用这些成员
          </button>
        )}
      </div>
      {rows.length > 0 && (
        <div className="sampling-frequency">
          <table aria-label="设计机会与实际入样">
            <thead>
              <tr>
                <th>对象</th>
                <th>组别</th>
                <th>{plan.design.constraint ? "附加条件前" : "设计机会"}</th>
                <th>入样轮数</th>
                <th>实际频率</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((u) => (
                <tr key={u.unit}>
                  <td>
                    {u.name}{" "}
                    {u.rows.length > 1 && <small>{u.rows.length} 行</small>}
                  </td>
                  <td>{u.stratum.join(" / ") || "全部"}</td>
                  <td>
                    {u.proposal_status === "mandatory"
                      ? "每轮必选"
                      : u.proposal_status === "excluded"
                        ? "没有名额"
                        : u.proposal_inclusion === null
                          ? "无法抽取"
                          : format(u.proposal_inclusion * 100) + "%"}
                  </td>
                  <td>{u.count}</td>
                  <td>
                    {selected.length
                      ? format((100 * u.count) / selected.length) + "%"
                      : "无可用轮次"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
