import { useState } from "react";
import { codeApi, type CodeRun, type ExecutionRecord } from "../../shared/api/code";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";

type Software = NonNullable<ExecutionRecord["software"]>;

const stages = {
  resolve: "核对版本",
  fetch: "获取公开软件包",
  build: "离线安装",
  verify: "核对安装结果",
};

function environmentNote(software: Software) {
  if (software.failure) return `${stages[software.failure.stage]}时中断`;
  const notes = [
    software.alternative && "替代方案",
    software.difference_count && `${software.difference_count} 处差异`,
    software.issue_count && `${software.issue_count} 项未能解析`,
  ].filter(Boolean);
  return notes.join("，");
}

function SoftwareDetails({ software }: { software: Software }) {
  const { failure, alternative, packages, differences, issue_count } = software;
  return (
    <div>
      {failure && <p>项目命令未运行。{failure.message}</p>}
      {alternative && <p><strong>替代方案</strong>　{alternative}</p>}
      {differences.length > 0 && (
        <>
          <strong>与项目文件的差异</strong>
          <ul>
            {differences.map((item, index) => (
              <li key={index}>
                {item.kind === "import" ? "脚本导入 " : "项目要求 "}
                <code>{[item.name, item.constraint].filter(Boolean).join(" ")}</code>
                {item.actual ? `，环境中为 ${item.actual}` : "，环境中未找到同名软件"}
                <small>{item.path}</small>
              </li>
            ))}
          </ul>
          {differences.some((item) => item.kind === "import") &&
            <p>脚本中的导入名称可能与软件包名称不同，仅凭名称无法断定缺少软件。</p>}
        </>
      )}
      {issue_count > 0 && <p>有 {issue_count} 项软件环境信息未能自动解析。</p>}
      {packages.length > 0 && (
        <>
          <strong>单独指定的软件包</strong>
          <ul>
            {packages.map((item) => {
              const source = item.source === "installed" ? "已预装" : item.source;
              const name = `${item.language === "r" ? "R" : "Python"}　${item.name} ${item.version}（${source}）`;
              return (
                <li key={name}>
                  {item.sha256 ? (
                    <details>
                      <summary>{name}</summary>
                      <code>SHA-256 {item.sha256}</code>
                    </details>
                  ) : name}
                </li>
              );
            })}
          </ul>
        </>
      )}
      {!failure && <p>这里记录程序可用的软件。实际调用了哪些，还需核对脚本和运行输出。</p>}
    </div>
  );
}

/** The method view has only a preview. The run record already fetched the full inventory. */
export function ProjectSoftware({ run, record }: {
  run: Pick<CodeRun, "id" | "research_id" | "environment">;
  record?: ExecutionRecord;
}) {
  const [open, setOpen] = useState(false);
  const preview = record?.software ?? (run.environment?.software as Software | undefined);
  const truncated = preview && (preview.package_count > preview.packages.length ||
    preview.difference_count > preview.differences.length);
  const read = useObjectRead(
    truncated && !record ? JSON.stringify([run.research_id, run.id]) : null,
    (signal) => codeApi.execution(run.research_id, run.id, signal),
    undefined,
    { enabled: open, reuseCompleted: true },
  );
  if (!preview) return null;
  const versions = [preview.runtimes.python && `Python ${preview.runtimes.python}`,
    preview.runtimes.r && `R ${preview.runtimes.r}`].filter(Boolean);
  const note = environmentNote(preview);
  return (
    <details className="project-software" onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>
        软件环境　{versions.join("、")}
        {note && <small data-failed={preview.failure ? true : undefined}>{note}</small>}
      </summary>
      {open && (
        <>
          {truncated && !read.value?.software && (
            <>
              <p>当前仅显示部分记录。</p>
              <ReadFeedback label="完整软件清单" {...read} />
            </>
          )}
          <SoftwareDetails software={read.value?.software ?? preview} />
        </>
      )}
    </details>
  );
}
