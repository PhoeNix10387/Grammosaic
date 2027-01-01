import { useEffect, useState } from "react";
import { codeApi, type CodeRun } from "../../shared/api/code";
import { ProjectReader } from "../files/ProjectReader";

type ExecutedSource = Pick<CodeRun,
  "id" | "research_id" | "code" | "workspace_snapshot" | "project" | "project_members"
>;

function ProjectCommand({ run, project }: {
  run: ExecutedSource;
  project: NonNullable<CodeRun["project"]>;
}) {
  const [open, setOpen] = useState(false);
  const count = Object.values(run.project_members ?? {}).filter(hash => hash !== null).length;
  return (
    <>
      <p>工作目录 <code>{project.cwd}</code>　<button type="button" className="text-button"
        onClick={() => setOpen(true)}>查看当时的项目</button></p>
      <pre>{run.code}</pre>
      <p>允许访问 {count} 个项目文件，实际读取情况需核对程序。</p>
      {project.paths?.length ? (
        <details>
          <summary>指定的访问范围（相对项目根目录）</summary>
          <pre>{project.paths.join("\n")}</pre>
        </details>
      ) : <small>访问范围为整个项目版本</small>}
      {open && (
        <ProjectReader
          research={run.research_id}
          project={{ id: project.project_id, revision: project.revision }}
          close={() => setOpen(false)}
        />
      )}
    </>
  );
}

function CompanionScript({ run, name }: { run: ExecutedSource; name: string }) {
  const [open, setOpen] = useState(false);
  const [source, setSource] = useState<string>();
  const [error, setError] = useState("");
  useEffect(() => {
    if (!open || source !== undefined) return;
    const controller = new AbortController();
    setError("");
    codeApi.script(run.research_id, run.id, name, controller.signal).then(
      (value) => { if (!controller.signal.aborted) setSource(value); },
      () => { if (!controller.signal.aborted) setError("未能读取本次运行保存的脚本"); },
    );
    return () => controller.abort();
  }, [run.research_id, run.id, open, name, source]);
  return (
    <details onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>{name} <small title={run.workspace_snapshot?.files[name]}>版本 {run.workspace_snapshot?.files[name].slice(0, 8)}</small></summary>
      {open && (error ? <p role="alert">{error}</p> : source === undefined
        ? <p role="status">正在读取脚本…</p> : <pre>{source}</pre>)}
    </details>
  );
}

export function RunScripts({ run }: { run: ExecutedSource }) {
  if (run.project) return <ProjectCommand key={run.id} run={run} project={run.project} />;
  const snapshot = run.workspace_snapshot;
  return (
    <>
      {snapshot && <p>本次执行的脚本 <strong>{snapshot.entry}</strong> <small title={snapshot.files[snapshot.entry]}>版本 {snapshot.files[snapshot.entry].slice(0, 8)}</small></p>}
      <pre>{run.code}</pre>
      {snapshot && Object.keys(snapshot.files).filter((name) => name !== snapshot.entry).map((name) =>
        <CompanionScript key={`${run.id}-${name}`} run={run} name={name} />
      )}
    </>
  );
}
