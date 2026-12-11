import { useEffect, useMemo, useState } from "react";
import { codeApi, type CodeArtifact } from "../../shared/api/code";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import { requestResearchAttachment } from "../../shared/ResearchElement";
import { useRelationshipRead } from "../analysis/useRelationships";
import {
  SavedSampleDistribution,
  tableDistributionPath,
} from "../samples/SavedSampleDistribution";
import {
  inclusionCounts,
  readResampling,
  samplingScale,
  type Draw,
  type SamplingResult,
} from "./resampling";
import "./sampling-result.css";

type Props = {
  researchId: string;
  runId: string;
  artifact: CodeArtifact;
  members: CodeArtifact;
  rowIndices?: number[] | null;
  onReference?: (ref: ResearchObjectReference | null) => void;
};
const format = (n: number) =>
  Number(n.toPrecision(4)).toLocaleString("zh-CN", {
    maximumSignificantDigits: 4,
  });

export function SamplingResultView(props: Props) {
  const { artifact, members } = props;
  const read = useRelationshipRead(
    JSON.stringify([
      artifact.url,
      artifact.sha256,
      members.url,
      members.sha256,
    ]),
    async (signal) => {
      const [draws, frame] = await Promise.all([
        codeApi.text(artifact.url, signal),
        codeApi.text(members.url, signal),
      ]);
      return readResampling(draws, frame);
    },
  );
  if (read.error)
    return (
      <p role="alert">
        {read.error}{" "}
        <a href={artifact.url} download>
          下载抽样表
        </a>
      </p>
    );
  if (!read.value) return <p role="status">正在读取抽样结果…</p>;
  if (props.rowIndices?.some((i) => !read.value?.draws[i]))
    return <p role="alert">原引用中的轮次不在这份抽样表中。</p>;
  return (
    <SamplingReader
      key={JSON.stringify(props.rowIndices)}
      result={read.value}
      {...props}
    />
  );
}

function SamplingReader({
  result,
  artifact,
  members,
  researchId,
  runId,
  rowIndices,
  onReference,
}: Props & { result: SamplingResult }) {
  const draws = useMemo(() => {
    const rows = rowIndices && new Set(rowIndices);
    return rows
      ? result.draws.filter((draw) => rows.has(draw.index))
      : result.draws;
  }, [result, rowIndices]);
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
        let failed = 0,
          above = 0,
          below = 0,
          equal = 0;
        for (const d of series) {
          if (d.estimate === null) failed++;
          else if (scale) {
            counts[scale.bin(d.estimate)]++;
            if (result.neutral !== null) {
              if (d.estimate > result.neutral) above++;
              else if (d.estimate < result.neutral) below++;
              else equal++;
            }
          }
        }
        return { scheme, series, counts, failed, above, below, equal };
      }),
    [schemes, scale, result.neutral],
  );
  const top = distributions.reduce(
    (max, { counts, series }) =>
      Math.max(max, ...counts.map((n) => n / series.length)),
    0,
  );
  const [filter, setFilter] = useState<{
    scheme: string;
    bin?: number;
    failed?: boolean;
  }>({ scheme: draws[0]?.scheme ?? "" });
  const [explicit, setExplicit] = useState(Boolean(rowIndices?.length));
  const [chosen, setChosen] = useState<number>();
  const [mapOpen, setMapOpen] = useState(false);
  const [detail, setDetail] = useState<"members" | "frequency" | null>(null);
  const subset = (schemes.get(filter.scheme) ?? []).filter((d) =>
    filter.failed
      ? d.estimate === null
      : filter.bin === undefined ||
        (d.estimate !== null && scale?.bin(d.estimate) === filter.bin),
  );
  const current = subset.find((d) => d.index === chosen) ?? subset[0];
  function select(next: typeof filter) {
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
  useEffect(() => {
    if (!mapOpen) onReference?.(explicit ? drawRef : null);
  }, [mapOpen, explicit, current?.index, artifact.name, runId]);
  if (!current) return <p role="status">所选范围内没有保存的抽样轮次。</p>;
  const memberRows = Array.from(new Set(current.members));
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
          {draws.length} 轮抽样，{schemes.size} 种方案
          {references
            .filter((r) => r.value !== null)
            .map((r) => (
              <span className={r.className} key={r.className}>
                {r.label} {format(r.value!)}
              </span>
            ))}
        </p>
      </header>
      {distributions.map(
        ({ scheme, series, counts, failed, above, below, equal }) => {
          return (
            <article key={scheme} className="sampling-scheme">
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
                  {series.length - failed} / {series.length} 轮有估计
                </span>
                {failed > 0 && (
                  <button
                    aria-pressed={filter.scheme === scheme && !!filter.failed}
                    onClick={() => select({ scheme, failed: true })}
                  >
                    查看 {failed} 轮未估计原因
                  </button>
                )}
                {result.neutral !== null && failed < series.length && (
                  <span>
                    {above} 轮高于参照，{below} 轮低于参照
                    {equal ? `，${equal} 轮相等` : ""}
                  </span>
                )}
              </div>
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
                                (100 * count) / (top * series.length) + "%",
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
                    <span>
                      柱高上限 {format(top * 100)}%，分母为本方案全部轮次
                    </span>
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
            <small>所选 {subset.length} 轮</small>
          ) : null}
        </h4>
        <div className="sampling-controls">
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
                  第 {d.label} 轮
                </option>
              ))}
            </select>
          </label>
          <strong>
            {current.estimate === null
              ? "未得到估计"
              : "估计值 " + format(current.estimate)}
          </strong>
        </div>
        {current.reason && <p>{current.reason}</p>}
        <div className="sampling-actions">
          {memberRows.length > 0 && (
            <button onClick={() => setMapOpen(true)}>
              查看 {memberRows.length} 条成员记录的地图与谱系
            </button>
          )}
          <button
            onClick={() =>
              drawRef && requestResearchAttachment(researchId, drawRef)
            }
          >
            讨论本轮
          </button>
          {memberRows.length > 0 && (
            <button
              aria-expanded={detail === "members"}
              onClick={() => setDetail(detail === "members" ? null : "members")}
            >
              本轮成员名单
            </button>
          )}
          <button
            aria-expanded={detail === "frequency"}
            onClick={() =>
              setDetail(detail === "frequency" ? null : "frequency")
            }
          >
            成员入样频率
          </button>
        </div>
        {detail === "members" && (
          <div className="sampling-frequency">
            <table aria-label="本轮成员名单">
              <thead>
                <tr>
                  <th>原表记录</th>
                  {result.fields.map((field) => (
                    <th key={field}>{field}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {current.members.map((index, i) => (
                  <tr key={i}>
                    <td>{index + 1}</td>
                    {result.frame[index].map((cell, j) => (
                      <td key={j}>{cell}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {detail === "frequency" && (
          <FrequencyTable draws={subset} result={result} />
        )}
      </section>
      <footer>
        <a href={artifact.url} download>
          下载各轮结果
        </a>
        <a href={members.url} download>
          下载成员表
        </a>
      </footer>
    </section>
  );
}

function FrequencyTable({
  draws,
  result,
}: {
  draws: Draw[];
  result: SamplingResult;
}) {
  const counts = inclusionCounts(draws, result.frame.length);
  const column = result.fields.includes("language")
    ? result.fields.indexOf("language")
    : result.fields.indexOf("glottocode");
  return (
    <div className="sampling-frequency">
      <p>分母为当前选中的 {draws.length} 轮，同一原表记录每轮最多计一次。</p>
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
                  {result.frame[i][column]} <small>#{i + 1}</small>
                </td>
                <td>{count}</td>
                <td>{format((count / draws.length) * 100)}%</td>
              </tr>
            ))}
        </tbody>
      </table>
    </div>
  );
}
