import { useEffect, useId, useRef, useState } from "react";
import { codeApi, type CodeArtifact } from "../../shared/api/code";
import {
  ResearchElement,
  requestResearchAttachment,
} from "../../shared/ResearchElement";
import { CodeArtifactPreview } from "./CodeArtifactPreview";

export function NativeSourceTable({
  researchId,
  runId,
  name,
  rowIndices,
}: {
  researchId: string;
  runId: string;
  name: string;
  rowIndices: number[];
}) {
  const id = useId();
  const region = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [source, setSource] = useState<{ artifact: CodeArtifact; text: string }>();
  const [error, setError] = useState("");
  useEffect(() => {
    if (!open) return;
    region.current?.focus({ preventScroll: true });
    const controller = new AbortController();
    const signal = controller.signal;
    setSource(undefined);
    setError("");
    void codeApi.read(researchId, runId, signal).then(async (run) => {
      const artifact = run.artifacts?.find((item) => item.name === name);
      if (!artifact) throw new Error("找不到原始数表。");
      const text = await codeApi.text(artifact.url, signal);
      if (!signal.aborted) setSource({ artifact, text });
    }).catch((cause: Error) => {
      if (!signal.aborted) setError(cause.message);
    });
    return () => controller.abort();
  }, [open, researchId, runId, name]);
  const reference = { kind: "code", run_id: runId, artifact_name: name } as const;
  return (
    <>
      <div className="native-source-actions">
        <ResearchElement
          researchId={researchId}
          reference={reference}
          label={open ? "收起原始数表" : "查看原始数表"}
          controls={id}
          expanded={open}
          onOpen={() => setOpen((value) => !value)}
        />
        <button
          type="button"
          title="整表"
          onClick={() => requestResearchAttachment(researchId, reference)}
        >
          引用到对话
        </button>
      </div>
      <div
        id={id}
        ref={region}
        role="region"
        aria-label="原始数表"
        tabIndex={-1}
        hidden={!open}
      >
        {open && (error ? (
          <p role="alert">{error}</p>
        ) : source ? (
          <CodeArtifactPreview
            name={name}
            mediaType="text/csv"
            text={source.text}
            url={source.artifact.url}
            researchId={researchId}
            runId={runId}
            rowIndices={rowIndices}
            locateSelection
          />
        ) : (
          <p role="status">正在读取原始数表…</p>
        ))}
      </div>
    </>
  );
}
