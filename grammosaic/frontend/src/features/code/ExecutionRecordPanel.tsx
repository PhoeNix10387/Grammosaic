import { useEffect, useState } from "react";
import {
  codeApi,
  type CodeRun,
  type ExecutionRecord,
} from "../../shared/api/code";
import { ProjectSoftware } from "./ProjectSoftware";
import { ArchiveDownload } from "./CsvSourceDownload";

function RebuildDetails({ record, path }: { record: ExecutionRecord; path: string }) {
  const facts = record.rebuild;
  const finished = facts.started && !["queued", "running"].includes(facts.state);
  return (
    <details>
      <summary>复算资料与核对范围</summary>
      {facts.started ? <p>
        {facts.program === "project" && `项目中允许读取 ${facts.project_files} 个文件，`}
        另行提供 {facts.mounted_files} 个文件、{facts.supplied_values} 项输入值。
        {facts.declared_uses > 0 && `程序作者说明了 ${facts.declared_uses} 项输入用途。`}
        实际纳入的记录和权重需从程序与结果明细核对。
      </p> : <p>尚无计算进程启动的记录，不能据此判断程序读过哪些资料。</p>}
      {!!facts.recovery_inputs.length && (
        <p>从中断或失败中取回的输入需单独核实完整性。涉及 {facts.recovery_inputs.join("、")}。</p>
      )}
      {facts.assessment_seed !== null && <p>评估时传入的随机种子为 {facts.assessment_seed}。</p>}
      {!!Object.keys(facts.case_seeds).length && (
        <details>
          <summary>传给各组的随机种子</summary>
          <pre>{Object.entries(facts.case_seeds).map(([k, v]) => k + "  " + v).join("\n")}</pre>
        </details>
      )}
      <p>{facts.stated_randomness ? "程序作者说明的随机设置为 " + facts.stated_randomness :
        "程序内部是否使用随机数、使用了哪些种子，未另行说明。"}</p>
      {!!facts.indexed_results.length && <p>可逐项核查的结果索引有 {facts.indexed_results.join("、")}。</p>}
      {record.previous_title && (
        <p>
          同名输出中有 {record.same_outputs.length} 个文件内容相同、{record.changed_outputs.length} 个不同。
          本次新增 {record.current_only.length} 个，原来独有 {record.previous_only.length} 个。
          仍需按行核对数值和含义。
        </p>
      )}
      {finished && (
        <>
          <p>仅供本人复核。包内含程序、可取回的输入、环境记录与输出摘要。受限资料的缺口列在清单中。</p>
          <ArchiveDownload
            key={path} path={path} name="Grammosaic-复算.zip"
            label="下载本次复算包" title="下载单次运行的私人复算资料（ZIP）"
          />
        </>
      )}
    </details>
  );
}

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
                  {record.rebuild.program === "project"
                    ? record.entry_changed ? "启动命令或工作目录有修改" : "启动命令和工作目录未变"
                    : record.entry_changed ? "主脚本有修改" : "主脚本内容未变"}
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
            </div>
          )}
          {record.software && <ProjectSoftware run={run} record={record} />}
          <RebuildDetails record={record} path={codeApi.rebuildPath(run.research_id, run.id)} />
          <details>
            <summary>
              {record.interpreter === "r" ? "R" : "Python"} {record.version}{" "}
              {record.software ? "的可用软件包与环境指纹" : "的运行环境和软件包"}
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
