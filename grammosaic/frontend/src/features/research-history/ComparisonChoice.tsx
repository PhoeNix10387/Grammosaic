import type { InquiryItem } from "../../shared/api/workspace";
import type { Visit } from "./inquiryLayout";
import { Icon } from "../../shared/Icon";

type Delivery = NonNullable<InquiryItem["prior_delivery"]>["tables"][number];

function PriorReading({
  reading,
  selected,
}: {
  reading?: Delivery | null;
  selected?: number;
}) {
  if (!reading)
    return <p className="comparison-caution">没有可核对的送达记录。</p>;
  return (
    <p className="comparison-caution">
      {reading.rows === 0 ? (
        "没有查到逐行数据送达的记录。"
      ) : reading.rows === reading.complete_rows ? (
        <>模型收到了 {reading.rows} 行的全部字段。</>
      ) : (
        <>
          模型收到了 {reading.rows} 行数据，
          {reading.complete_rows > 0
            ? `其中 ${reading.complete_rows} 行字段齐全，${reading.rows - reading.complete_rows} 行只收到部分字段。`
            : "每行都只收到部分字段。"}
          {!!reading.common_columns && `有 ${reading.common_columns} 列在这些行中全部送达。`}
        </>
      )}
      {!!selected && (
        <>
          选中的 {selected} 行中有 {reading.selected_rows} 行可核实送达过数据。
        </>
      )}
      {reading.summary && "模型收到了汇总值。"}
      {reading.other_reading && "查到文本或文件片段等读取记录。"}
      {reading.uncertain && "还有未确认的送达记录。"}
    </p>
  );
}

export function ComparisonChoice({
  item,
  visit,
  history = false,
}: {
  item: InquiryItem;
  visit: Visit;
  history?: boolean;
}) {
  const {
    content,
    selection_snapshot: snapshot,
    prior_delivery: delivery,
  } = item;
  if (content.kind !== "comparison" || !content.selection) return null;
  const { focus, unselected, screens, prediction } = content.selection;
  const file = snapshot?.file;
  return (
    <article
      className="comparison-choice"
      aria-label={`第 ${item.version} 版选择`}
    >
      <small className="comparison-edition">
        <strong>第 {item.version} 版</strong>
        <span>{item.origin.actor === "user" ? "研究者" : "研究助手"}</span>
        <time dateTime={item.updated_at}>
          {new Date(item.updated_at).toLocaleString("zh-CN")}
        </time>
      </small>
      <p>
        <strong>关注</strong>　{focus}
      </p>
      {history && <p>当时的理由　{content.reason}</p>}
      {unselected && <p>未选　{unselected}</p>}
      {history && delivery?.incomplete && (
        <p className="comparison-caution">
          这版之前的送达历史有缺档，计数可能不全。
        </p>
      )}
      {screens?.map((screen, i) => {
        const {
          run_id,
          artifact_name,
          selected_rows: selected,
          not_estimated: rule,
        } = screen;
        const table = snapshot?.tables[i];
        const examples = table?.examples;
        const open = (rows?: number[]) =>
          visit(
            {
              kind: "code",
              id: run_id,
              artifact_name,
              ...(rows && { row_indices: rows }),
            },
            artifact_name,
          );
        return (
          <div className="comparison-screen" key={i}>
            <div>
              <button type="button" onClick={() => open()}>
                <Icon name="table" size={16} />
                {artifact_name}
              </button>
              {table && (
                <span>
                  {table.rows} 行 × {table.columns} 列
                </span>
              )}
              <span>{screen.unit}</span>
              {!!selected?.length && (
                <button type="button" onClick={() => open(selected)}>
                  查看选中的 {selected.length} 行
                </button>
              )}
            </div>
            {rule && (
              <div>
                <span>
                  未能估计
                  {table?.not_estimated != null && ` ${table.not_estimated} 行`}
                  （{rule.column} 为{" "}
                  {rule.values.map((v) => JSON.stringify(v)).join("、")}）
                </span>
                {!!examples?.length && (
                  <button type="button" onClick={() => open(examples)}>
                    查看未估计的
                    {(table?.not_estimated ?? 0) > examples.length && "前"}{" "}
                    {examples.length} 行
                  </button>
                )}
              </div>
            )}
            {history && (
              <PriorReading
                reading={delivery?.tables[i]}
                selected={selected?.length}
              />
            )}
          </div>
        );
      })}
      {prediction && (
        <div className="comparison-screen">
          <p>预测范围　{prediction.scope}</p>
          <p>判别条件　{prediction.criterion}</p>
          {prediction.file_id && file && (
            <button
              type="button"
              onClick={() => {
                const id = prediction.file_id!;
                visit(
                  {
                    kind: "evidence",
                    id,
                    location: { kind: "upload", id, version: file.sha256 },
                  },
                  file.filename,
                );
              }}
            >
              查看拟检验的原件　{file.filename}
            </button>
          )}
          {history && prediction.file_id && (
            <PriorReading reading={delivery?.prediction_file} />
          )}
        </div>
      )}
      {history && snapshot && (
        <details>
          <summary>核对记录截止点和文件指纹</summary>
          <p>截至事件 {snapshot.through_event_id}</p>
          {snapshot.tables.map((table, i) => (
            <p key={i}>
              {screens?.[i]?.artifact_name}　SHA-256　{table.sha256}
            </p>
          ))}
          {file && (
            <p>
              {file.filename}　SHA-256　{file.sha256}
            </p>
          )}
        </details>
      )}
    </article>
  );
}
