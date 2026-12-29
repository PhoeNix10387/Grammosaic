import { useEffect, useState } from "react";
import { changesFor, type ChangeTarget, type ReadingUpdate } from "../../shared/api/report";
import type { CitedRow } from "../evidence/SourceReadings";
import { FileReader } from "../files/FileShelf";
import type { Study } from "../../shared/study";
import { Modal } from "../../shared/Modal";
import { ModalAssistantContext } from "../../shared/ModalAssistant";
import { formatPoints } from "../../shared/formatNumber";
import { ContributionChanges } from "./ContributionChanges";
import "./reading-changes.css";

type Pair = NonNullable<ReadingUpdate["matched"]>[number];
type Side = Pair["before"];
type Rate = Side["focal"];
type Props = {
  study: Study;
  target: ChangeTarget;
  revision: string;
  onComparisons?: (items: ReadingUpdate[] | undefined) => void;
  openChart: (chart: NonNullable<ReadingUpdate["after"]["chart"]>) => void;
  openEdition: (id: string) => void;
};

const percent = (r: Rate) => formatPoints(100 * r.rate) + "%";
function difference(value: number) {
  return (value > 0 ? "+" : "") + formatPoints(value * 100).replace(/^-/, "−") + " 个百分点";
}
function ResultCell({ rate, weighted }: { rate: Rate; weighted: boolean }) {
  return (
    <td>
      <div className="reading-rate">
        <b>{percent(rate)}</b>
        <span>
          {weighted && "权重和 "}{rate.numerator} / {rate.denominator}
        </span>
      </div>
      <div aria-hidden="true" className="reading-rate-track">
        <div style={{ width: 100 * rate.rate + "%" }} />
      </div>
    </td>
  );
}

function MatchedRates({ pair, read, research }: { pair: Pair; read: (row: CitedRow) => void; research: string }) {
  const { before, after, members } = pair;
  return (
    <section className="reading-rates">
      <h3>{before.outcome}</h3>
      {before.weighting && before.weighting === after.weighting && <p>{before.weighting}</p>}
      <table>
        <thead>
          <tr>
            <th>比较对象</th>
            <th>
              原来的范围<span>{before.scope}</span>
              {before.weighting !== after.weighting && <span>{before.weighting || "每条记录等权"}</span>}
            </th>
            <th>
              后来的范围<span>{after.scope}</span>
              {before.weighting !== after.weighting && <span>{after.weighting || "每条记录等权"}</span>}
            </th>
          </tr>
        </thead>
        <tbody>
          {(["focal", "reference"] as const).map((side) => {
            const a = before[side],
              b = after[side];
            if (!a || !b) return null;
            return (
              <tr key={side}>
                <th scope="row">{a.label}{a.label !== b.label && <span>现名为{b.label}</span>}</th>
                <ResultCell rate={a} weighted={!!before.weighting} />
                <ResultCell rate={b} weighted={!!after.weighting} />
              </tr>
            );
          })}
          {before.reference && before.difference != null && after.difference != null && (
            <tr className="reading-difference">
              <th scope="row">
                {before.focal.label} 减 {before.reference.label}
              </th>
              <td>{difference(before.difference)}</td>
              <td>{difference(after.difference)}</td>
            </tr>
          )}
        </tbody>
      </table>
      {pair.limitation && <p className="reading-scope">{pair.limitation}</p>}
      {pair.contributions && <ContributionChanges pair={pair} research={research} />}
      {members && members.length > 0 && (
        <details className="reading-members">
          <summary>查看 {members.length} 项分母变动，涉及 {new Set(members.map(({ row }) => row.number)).size} 条原始记录</summary>
          <div
            className="reading-member-scroll"
            tabIndex={0}
            role="region"
            aria-label="变动的原始记录"
          >
            <table>
              <thead>
                <tr>
                  <th>回到原表</th>
                  <th>比较对象</th>
                  <th>变化</th>
                  {members[0].row.columns.map((column) => (
                    <th key={column}>{column}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {members.map(({ row, entered, group }) => (
                  <tr key={JSON.stringify([group, row.number])}>
                    <td>
                      <button
                        className="text-button"
                        type="button"
                        title={row.filename}
                        onClick={() => read(row)}
                      >
                        第 {row.number} 行
                      </button>
                    </td>
                    <td>{group}</td>
                    <td>{entered ? "本次计入" : "本次未计入"}</td>
                    {row.cells.map((cell, i) => (
                      <td key={i}>{cell}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
      {members?.length === 0 && <p>两次分母对应的原始记录完全相同。</p>}
      {!members && !pair.contributions && !pair.limitation && (
        <p className="reading-scope">没有能逐条对应的成员清单，可打开原图查阅各自的分母。</p>
      )}
    </section>
  );
}

function IndependentScope({
  edition,
  label,
  showScope,
}: {
  edition: ReadingUpdate["before"];
  label: string;
  showScope: boolean;
}) {
  return (
    <section className="separate-reading">
      <h4>{label}</h4>
      {showScope && (
        <>
          <p>{edition.scope ?? edition.title}</p>
          <p>{edition.statement}</p>
        </>
      )}
      {edition.separate?.map((item) => (
        <div key={item.index}>
          <p>
            <strong>{item.outcome}</strong>　{item.scope}
          </p>
          {item.weighting && <p>{item.weighting}</p>}
          {[item.focal, item.reference].map(
            (g, i) =>
              g && (
                <p key={i}>
                  {g.label}　{!item.weighting && g.numerator + "/" + g.denominator + "　"}
                  {percent(g)}
                </p>
              ),
          )}
          {item.reference && item.difference != null && (
            <p>前一组减后一组为 {difference(item.difference)}</p>
          )}
        </div>
      ))}
    </section>
  );
}

/** Fetch the notice only for the actual reading, not every item in the project.
 * Checking details and comparing original records are deliberate reader actions. */
export function ReadingChanges({ study, target, revision, openEdition, openChart, onComparisons }: Props) {
  const id = study.server.id;
  const place = JSON.stringify([id, target]);
  const [received, setReceived] = useState<{ place: string; items: ReadingUpdate[] }>();
  const [selected, setSelected] = useState<string>();
  const [detail, setDetail] = useState<ReadingUpdate>();
  const [error, setError] = useState("");
  const [row, setRow] = useState<CitedRow>();
  const [attempt, retry] = useState(0);
  const reviewed = study.context.reading_place?.reviewed_changes ?? [];
  const items = received?.place === place ? received.items : [];
  const active = selected ? items.find((item) => item.id === selected) : undefined;
  const unseen = items.filter((item) => !reviewed.includes(item.id));
  const lead = unseen[0] ?? items[0];
  const shown = active?.id === detail?.id ? detail : undefined;
  useEffect(() => {
    onComparisons?.(received?.place === place ? received.items : undefined);
    return () => onComparisons?.(undefined);
  }, [place, received, onComparisons]);
  const file =
    row && study.server.files?.find((f) => f.id === row.file_id && f.sha256 === row.sha256);
  useEffect(() => {
    setSelected(undefined);
    setDetail(undefined);
    setRow(undefined);
  }, [place]);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    changesFor(id, target, signal).then(
      (items) => {
        if (!signal.aborted && Array.isArray(items)) setReceived({ place, items });
      },
      () => {
        if (!signal.aborted) setReceived(undefined);
      },
    );
    return () => controller.abort();
  }, [place, revision, attempt]);
  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    const { signal } = controller;
    setError("");
    setDetail(undefined);
    changesFor(id, target, signal, active.id)
      .then(([value]) => {
        if (signal.aborted) return;
        if (value?.id !== active.id) throw new Error("这项判断已有变化，请重新查看。");
        setDetail(value);
      })
      .catch((error: Error) => {
        if (!signal.aborted) setError(error.message);
      });
    return () => controller.abort();
  }, [place, active?.id, attempt]);
  if (!lead) return null;

  const seen = (key: string) => {
    if (!reviewed.includes(key))
      study.updateContext({ reading_place: { reviewed_changes: [...reviewed, key] } });
  };
  const close = () => {
    if (shown) seen(shown.id);
    setSelected(undefined);
    setRow(undefined);
  };
  const caption = lead.after.scope || lead.after.title;
  return (
    <>
      <aside
        className="reading-change-strip"
        aria-label="与当前阅读有关的变化"
        data-read={!unseen.length}
      >
        {unseen.length > 0 && (
          <span title={caption}>
            <strong>同一问题有新比较</strong>　{caption}
          </span>
        )}
        <button type="button" className="text-button" onClick={() => setSelected(lead.id)}>
          {unseen.length ? "对照两次结果" : "回看两次结果"}
        </button>
        {!!unseen.length && (
          <button type="button" className="text-button" onClick={() => seen(lead.id)}>
            收起提示
          </button>
        )}
      </aside>
      {active && (
        <ModalAssistantContext.Provider value={null}>
          <Modal
            title="两次比较的依据"
            className="reading-update-window"
            close={close}
            footer={
              <>
                <button type="button" onClick={close}>
                  留在原处
                </button>
                {shown?.after.chart && (
                  <button
                    type="button"
                    onClick={() => {
                      close();
                      openChart(shown.after.chart!);
                    }}
                  >
                    查看新图
                  </button>
                )}
                {shown?.after.report_id && (
                  <button
                    type="button"
                    onClick={() => {
                      close();
                      openEdition(shown.after.report_id!);
                    }}
                  >
                    打开相关报告
                  </button>
                )}
              </>
            }
          >
            <div className="reading-update-body">
              {items.length > 1 && (
                <select
                  aria-label="选择相关比较"
                  value={active.id}
                  onChange={(event) => {
                    if (shown) seen(shown.id);
                    setRow(undefined);
                    setSelected(event.target.value);
                  }}
                >
                  {items.map((item, index) => (
                    <option key={item.id} value={item.id}>
                      {index + 1}. {[...new Set([item.question, item.after.title].filter(Boolean))].join("　")}
                    </option>
                  ))}
                </select>
              )}
              <p className="reading-question">{active.question}</p>
              <p>{active.reason}</p>
              {error ? (
                <p role="alert">
                  {error}{" "}
                  <button type="button" onClick={() => retry((n) => n + 1)}>
                    重试
                  </button>
                </p>
              ) : !shown ? (
                <p role="status">正在核对两次比较使用的原表…</p>
              ) : (
                <>
                  {shown.matched?.map((pair) => (
                    <MatchedRates key={pair.before.index} pair={pair} read={setRow} research={id} />
                  ))}
                  {row && !file && <p role="alert">找不到当时那份原表。仍可核对当时保存的结果。</p>}
                  {(!shown.matched?.length ||
                    !!shown.before.separate?.length ||
                    !!shown.after.separate?.length) && (
                    <details className="reading-separate" open={!shown.matched?.length}>
                      <summary>
                        {shown.matched?.length ? "分别查看其他计算及权重" : "分别查看两项结果"}
                      </summary>
                      <p>{shown.separate_reason ?? "比较对象或计数规则未能一一对应，各项按原有口径列出。"}</p>
                      <IndependentScope
                        label="原来的比较"
                        edition={shown.before}
                        showScope={!shown.matched?.length}
                      />
                      <IndependentScope
                        label="后来的比较"
                        edition={shown.after}
                        showScope={!shown.matched?.length}
                      />
                    </details>
                  )}
                </>
              )}
            </div>
          </Modal>
          {row && file && (
            <FileReader
              research={id}
              reading={file}
              row={row.number}
              expected={row}
              close={() => setRow(undefined)}
            />
          )}
        </ModalAssistantContext.Provider>
      )}
    </>
  );
}
