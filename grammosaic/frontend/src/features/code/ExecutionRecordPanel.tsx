import { useEffect, useState } from "react";
import {
  codeApi,
  type CodeRun,
  type ExecutionRecord,
} from "../../shared/api/code";

export function ExecutionRecordPanel({
  run,
}: {
  run: Pick<CodeRun, "id" | "research_id" | "environment">;
}) {
  const [record, setRecord] = useState<ExecutionRecord>();
  const [failed, setFailed] = useState(false);
  const [query, setQuery] = useState("");
  const recorded = !!run.environment?.runtime_sha256;
  useEffect(() => {
    if (!recorded) return;
    const controller = new AbortController();
    codeApi.execution(run.research_id, run.id, controller.signal).then(
      (data) => {
        if (!controller.signal.aborted) setRecord(data);
      },
      () => {
        if (!controller.signal.aborted) setFailed(true);
      },
    );
    return () => controller.abort();
  }, [run.id, run.research_id, recorded]);

  const packages = Object.entries(record?.packages ?? {}).filter(([name]) =>
    name.toLowerCase().includes(query.trim().toLowerCase()),
  );
  return (
    <>
      <h4>计算依据</h4>
      {record ? (
        <>
          {record.previous_title && (
            <div className="execution-changes">
              <strong>与「{record.previous_title}」相比</strong>
              <ul>
                <li>
                  {record.changed_inputs.length
                    ? "输入有变化的项目为 " + record.changed_inputs.join("、")
                    : "交给程序的数据未变"}
                </li>
                {record.source_references_changed && (
                  <li>输入的来源引用有变化</li>
                )}
                <li>
                  {record.entry_changed ? "主脚本有修改" : "主脚本内容未变"}
                </li>
                {!!record.changed_helpers.length && (
                  <li>
                    辅助脚本有变化的项目为 {record.changed_helpers.join("、")}
                  </li>
                )}
                <li>
                  {record.runtime_changed
                    ? "运行环境有变化"
                    : "记录的运行环境未变"}
                </li>
              </ul>
              <small>
                实际纳入了哪些记录，还要看程序怎样筛选和使用这些数据。
              </small>
            </div>
          )}
          <details>
            <summary>
              {record.interpreter === "r" ? "R" : "Python"} {record.version}{" "}
              的运行环境和软件包
            </summary>
            <input
              type="search"
              aria-label="查找软件包"
              placeholder="查找软件包"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
            {packages.length ? (
              <pre>
                {packages
                  .map(([name, version]) => name + "  " + version)
                  .join("\n")}
              </pre>
            ) : (
              <p>没有找到这个软件包。</p>
            )}
            <small>环境指纹</small>
            <pre>{record.runtime_sha256}</pre>
            <small>程序与输入指纹</small>
            <pre>{record.invocation_sha256}</pre>
          </details>
        </>
      ) : failed ? (
        <p role="alert">未能核对本次执行记录。</p>
      ) : (
        <p>
          {recorded
            ? "正在核对本次计算的程序和输入…"
            : "还没有完整的执行记录。"}
        </p>
      )}
    </>
  );
}
