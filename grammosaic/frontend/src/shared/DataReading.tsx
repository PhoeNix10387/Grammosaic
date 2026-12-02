import { useEffect, useRef, useState } from "react";
import type { components } from "./api/generated";
import { request } from "./api/client";
import { relationshipApi } from "./api/relationships";
import { WidePreparationOverview } from "../features/samples/WidePreparationOverview";
import { InclusionResult } from "../features/results/InclusionResult";

type S = components["schemas"];
export function DataReading({
  research,
  position,
}: {
  research: string;
  position: S["DataPosition-Output"];
}) {
  const [value, setValue] = useState<S["PreparationOut"] | S["JobOut"]>();
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const target = position.request;
  const content = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!value || !content.current) return;
    const container = content.current.closest<HTMLElement>(
      ".modal-body, dialog, .preparation-view, .relationship-panel",
    );
    if (!container) return;
    // The owned metadata arrives before the inner map/member read. Restore after
    // its content grows, without adding a second scroll container or a saved state.
    let observer: ResizeObserver | undefined;
    const restore = () => {
      container.scrollTop = position.scroll;
      if (container.scrollTop >= position.scroll) observer?.disconnect();
    };
    if (typeof ResizeObserver !== "undefined") {
      observer = new ResizeObserver(restore);
      observer.observe(content.current);
    }
    restore();
    const cancel = () => observer?.disconnect();
    container.addEventListener("wheel", cancel, { passive: true, once: true });
    container.addEventListener("pointerdown", cancel, { once: true });
    container.addEventListener("keydown", cancel, { once: true });
    return () => {
      observer?.disconnect();
      container.removeEventListener("wheel", cancel);
      container.removeEventListener("pointerdown", cancel);
      container.removeEventListener("keydown", cancel);
    };
  }, [value, position.scroll]);
  useEffect(() => {
    const abort = new AbortController();
    setValue(undefined);
    setError("");
    const read =
      target.kind === "wide"
        ? request<S["PreparationOut"]>(
            `/researches/${encodeURIComponent(research)}/preparations/${encodeURIComponent(target.preparation_job_id)}`,
            { signal: abort.signal },
          )
        : relationshipApi.job(research, target.job_id, abort.signal);
    void read
      .then((v) => {
        if (abort.signal.aborted) return;
        if (target.kind === "wide") {
          const p = v as S["PreparationOut"];
          if (
            p.id !== target.preparation_job_id ||
            p.generation !== target.read.expected_generation ||
            p.preparation_id !== target.read.preparation_id ||
            p.source_preparation_id !== target.read.source_preparation_id
          )
            throw Error("原资料身份已变化。");
        } else {
          const j = v as S["JobOut"];
          if (
            j.id !== target.job_id ||
            j.inclusion_input_id !== target.read.inclusion_input_id ||
            j.content_result_id !== target.read.content_result_id
          )
            throw Error("原纳入结果身份已变化。");
        }
        setValue(v);
      })
      .catch((e) => {
        if (!abort.signal.aborted) setError(String(e));
      });
    return () => abort.abort();
  }, [research, target, retry]);
  if (error)
    return (
      <div role="alert">
        {error}
        <button onClick={() => setRetry((n) => n + 1)}>重试</button>
      </div>
    );
  if (!value) return <p role="status">读取原研究资料…</p>;
  return (
    <section ref={content} aria-label="原资料阅读">
      {target.kind === "wide" ? (
        <WidePreparationOverview
          researchId={research}
          preparation={value as S["PreparationOut"]}
          initialWideRead={target.read}
        />
      ) : (
        <InclusionResult
          research={research}
          job={value as S["JobOut"]}
          initialRequest={target}
        />
      )}
    </section>
  );
}
