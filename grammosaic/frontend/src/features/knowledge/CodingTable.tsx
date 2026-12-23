import { useState, type FormEvent } from "react";
import { request } from "../../shared/api/client";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import { base, type Edition, type Target } from "./editions";

type Page = {
  total: number;
  next_offset?: number | null;
  columns: string[];
  records: {
    index: number;
    values: Record<string, string>;
    target?: Target;
    original_rows?: Record<string, Record<string, number[]>>;
  }[];
};

export function CodingTable({
  research,
  entry,
  select,
  selection,
}: {
  research: string;
  entry: Edition;
  select: (target: Target) => void;
  selection?: Target;
}) {
  const table = entry.table!;
  const [offset, page] = useState(0);
  const [match, filter] = useState<Record<string, string>>({});
  const [only, restrict] = useState(!!selection?.row_indices?.length);
  const body = JSON.stringify({
    id: entry.id,
    offset,
    limit: 10,
    match,
    rows: only ? selection?.row_indices : undefined,
  });
  const result = useObjectRead(research + body, (signal) =>
    request<Page>(base(research) + "/rows", {
      method: "POST",
      readOnly: true,
      body,
      signal,
    }),
  );
  const data = result.value;
  const checked = new Set(entry.review?.checked_rows);
  function search(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const value = String(f.get("value"));
    filter(value ? { [String(f.get("field"))]: value } : {});
    page(0);
  }
  return (
    <div className="knowledge-grid">
      <form onSubmit={search} className="knowledge-filter">
        <select aria-label="筛选字段" name="field" defaultValue={table.key[0]}>
          {Object.keys(table.fields).map((k) => (
            <option key={k} value={k}>
              {table.fields[k]}
            </option>
          ))}
        </select>
        <input
          aria-label="按字段值查找"
          name="value"
          placeholder="输入完整取值"
        />
        <button type="submit" className="text-button">
          查找
        </button>
        {Object.keys(match).length > 0 && (
          <button
            type="reset"
            className="text-button"
            onClick={() => {
              filter({});
              page(0);
            }}
          >
            清除
          </button>
        )}
        {selection?.row_indices?.length && (
          <button
            type="button"
            className="text-button"
            onClick={() => {
              restrict(!only);
              page(0);
            }}
          >
            {only ? "整表" : "只看选区"}
          </button>
        )}
      </form>
      <ReadFeedback label="编码表" {...result} />
      {data && (
        <>
          <div className="knowledge-cells">
            <table>
              <thead>
                <tr>
                  <th>记录</th>
                  {data.columns.map((k) => (
                    <th key={k} scope="col" title={k}>
                      {table.fields[k]}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.records.map((r) => (
                  <tr key={r.index}>
                    <th scope="row">
                      {r.index + 1}
                      {checked.has(r.index) && (
                        <span aria-label="已核读" title="研究者已核读">
                          {" "}
                          ✓
                        </span>
                      )}
                    </th>
                    {data.columns.map((k) => {
                      const value = r.values[k];
                      const unknown = table.unknown?.[k]?.includes(value);
                      const meaning = table.labels?.find(
                        (x) => x.column === k && x.code === value,
                      )?.label;
                      const label =
                        (meaning
                          ? meaning + "（" + (value || "空值") + "）"
                          : value || "空值") + (unknown ? "（未定）" : "");
                      return (
                        <td
                          key={k}
                          data-highlighted={
                            (selection?.column === k && only) || undefined
                          }
                        >
                          {r.target ? (
                            <button
                              type="button"
                              className="text-button"
                              title={
                                "核对第" +
                                (r.index + 1) +
                                "条的" +
                                table.fields[k]
                              }
                              onClick={() =>
                                select({ ...r.target!, column: k })
                              }
                            >
                              {label}
                            </button>
                          ) : (
                            label
                          )}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="knowledge-controls">
            <small>
              {data.total
                ? `${offset + 1}–${offset + data.records.length} / ${data.total} 条`
                : "未找到相符的记录"}
            </small>
            {offset > 0 && (
              <button
                type="button"
                className="text-button"
                onClick={() => page(Math.max(0, offset - 10))}
              >
                上十条
              </button>
            )}
            {data.next_offset != null && (
              <button
                type="button"
                className="text-button"
                onClick={() => page(data.next_offset!)}
              >
                下十条
              </button>
            )}
          </div>
          {data.records.length === 1 &&
            data.records[0].original_rows &&
            Object.entries(data.records[0].original_rows).map(
              ([file, fields]) => (
                <p key={file}>
                  <small>
                    {file}　原记录序号（从 1 起）{" "}
                    {Array.from(new Set(Object.values(fields).flat()))
                      .map((n) => n + 1)
                      .join("、") || "无"}
                  </small>
                </p>
              ),
            )}
        </>
      )}
      <details>
        <summary>字段与判读依据</summary>
        <dl>
          {Object.entries(table.fields).map(([k, v]) => (
            <div key={k}>
              <dt>{k}</dt>
              <dd>
                {v}
                {table.labels
                  ?.filter((x) => x.column === k)
                  .map((x) => (
                    <span key={x.code}>
                      　{x.code || "空值"} = {x.label}
                    </span>
                  ))}
                {table.unknown?.[k]?.length
                  ? "。未定值 " +
                    table.unknown[k].map((x) => x || "空值").join("、")
                  : ""}
              </dd>
            </div>
          ))}
        </dl>
        {table.criterion && (
          <p>
            {String(table.criterion.title)}　{String(table.criterion.statement)}
          </p>
        )}
        {table.links?.map((l, i) => (
          <p key={i}>
            {l.columns.join("、")}　{l.source}
          </p>
        ))}
        {table.adjustments?.map((a, i) => (
          <p key={i}>
            {a.key.join(" / ")}　
            {a.exclude
              ? "不计入"
              : Object.entries(a.values ?? {})
                  .map(([k, v]) => table.fields[k] + "改为 " + v)
                  .join("，")}
            。{a.reason}
          </p>
        ))}
        {table.recipe && (
          <p>
            执行环境　{table.recipe.language === "r" ? "R" : "Python"}。脚本
            {table.recipe.scripts_available ? "可读取" : "未保留"}。
            {table.recipe.inputs.length} 个直接输入，
            {table.recipe.inputs.filter((f) => f.available).length}{" "}
            个随版保留。可请助手核对能否从原件重算。
          </p>
        )}
      </details>
    </div>
  );
}
