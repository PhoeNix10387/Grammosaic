import { useEffect, useState } from "react";
import { codeApi, type CodeRun } from "../../shared/api/code";

type ExecutedSource = Pick<CodeRun, "id" | "research_id" | "code" | "workspace_snapshot">;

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
