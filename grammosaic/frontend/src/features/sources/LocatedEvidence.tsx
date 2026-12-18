import { TraceButton, describe } from "../evidence/EvidenceReader";
import { formatNumber } from "../../shared/formatNumber";
import React, { useEffect, useRef, useState } from "react";
import {
  navigationApi,
  type NavigationOut,
  type NavigationRequest,
} from "../../shared/api/navigation";
import { ReadFeedback } from "../../shared/ReadFeedback";
import type { ResearchContinuity } from "../../shared/api/continuity";
import type { Study } from "../../shared/study";
import {
  applyNavigation,
  validateNavigation,
  type EvidenceNavigation,
  type ReadingPosition,
} from "./evidenceNavigation";
import { ContinuityControls } from "../analysis/ContinuityControls";

export function LocatedEvidence({
  research,
  task,
  reference,
  study,
  returnTo,
  onNavigate,
  mode = "fields",
  label = "查看依据",
}: {
  mode?: "fields" | "object";
  label?: string;
  research: string;
  task: string;
  reference: string;
  study?: Study;
  returnTo?: ReadingPosition;
  onNavigate?: EvidenceNavigation;
}) {
  const origin: ReadingPosition | undefined =
    returnTo ??
    (mode === "object"
      ? undefined
      : {
          kind: "reference",
          task_id: task,
          reference,
          scroll: 0,
        });
  const identity = JSON.stringify([research, task, reference, origin]);
  const [opening, setOpening] = useState<ResearchContinuity | null>(null);
  useEffect(() => setOpening(null), [identity]);
  const [open, setOpen] = useState(false),
    [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<{
    identity: string;
    value?: NavigationOut;
    pending?: boolean;
    error?: string;
  }>({ identity });
  const cached = useRef<{ identity: string; value: NavigationOut } | undefined>(
    undefined,
  );
  const pending = useRef(false);
  const active = useRef(identity);
  active.current = identity;
  const latest = useRef(study);
  latest.current = study;
  const alive = useRef(true),
    opened = useRef(open);
  opened.current = open;
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  useEffect(() => {
    if (!open) return;
    if (cached.current?.identity === identity) {
      setState({ identity, value: cached.current.value });
      return;
    }
    const controller = new AbortController();
    pending.current = true;
    setState({ identity, pending: true });
    const body: NavigationRequest = {
      task_id: task,
      reference,
      return_to: origin,
    };
    void navigationApi
      .resolve(
        research,
        body,
        AbortSignal.any([controller.signal, AbortSignal.timeout(30000)]),
      )
      .then((value) => {
        if (controller.signal.aborted || active.current !== identity) return;
        if (
          mode === "object" &&
          (value.status === "unknown" || value.target?.kind === "reference")
        )
          throw new Error("暂无可打开的材料。");
        validateNavigation(value, research, body);
        cached.current = { identity, value };
        setState({ identity, value });
      })
      .catch((e: Error) => {
        if (!controller.signal.aborted && active.current === identity)
          setState({ identity, error: e.message });
      })
      .finally(() => {
        if (!controller.signal.aborted) pending.current = false;
      });
    return () => {
      controller.abort();
      pending.current = false;
    };
  }, [identity, open, attempt, mode]);
  const visible =
    state.identity === identity ? state : { identity, pending: open };
  const resolved = visible.value;
  const continuity =
    study && resolved?.target
      ? {
          ...(study.context.continuity ?? {
            version: "research-continuity-v1" as const,
          }),
          reading: resolved.target,
          return_to: resolved.return_to ?? null,
        }
      : null;
  useEffect(() => {
    if (mode === "object" && resolved?.target && latest.current && open) {
      setOpening({
        ...(latest.current.context.continuity ?? {
          version: "research-continuity-v1" as const,
        }),
        reading: resolved.target,
        return_to: resolved.return_to ?? null,
      });
    }
  }, [mode, resolved, identity, open]);
  const navigate = () => {
    if (
      !resolved ||
      !alive.current ||
      !opened.current ||
      active.current !== identity ||
      latest.current?.server.id !== research
    )
      return;
    if (onNavigate) onNavigate(resolved);
    else applyNavigation(latest.current, resolved);
  };
  if (mode === "object")
    return (
      <>
        <button
          type="button"
          disabled={!study || !!visible.pending || !!opening}
          onClick={() => {
            setOpen(true);
            setAttempt((value) => value + 1);
            if (continuity) setOpening(continuity);
          }}
        >
          {visible.pending || opening ? "正在打开…" : label}
        </button>
        {visible.error && <small role="status">{visible.error}</small>}
        {study && (
          <ContinuityControls
            key={`${identity}:${attempt}`}
            study={study}
            value={opening}
            autoSave={!!opening}
            quiet
            onSaved={() => {
              setOpening(null);
              navigate();
            }}
          />
        )}
      </>
    );
  return (
    <details onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>查看引用的源字段</summary>
      <ReadFeedback
        label="原引用字段"
        error={visible.error}
        pending={!!visible.pending}
        retry={() => {
          if (!pending.current) {
            pending.current = true;
            setAttempt((value) => value + 1);
          }
        }}
      />
      {visible.value && (
        <>
          <Fields value={visible.value.value} />
          {visible.value.origins?.map((target, index) => (
            <TraceButton
              key={JSON.stringify(target)}
              target={target}
              research={research}
              label={"查看依据　" + (describe(target) || "原件 " + (index + 1))}
            />
          ))}
          {study && continuity && (
            <>
              <button
                type="button"
                disabled={!!opening}
                onClick={() => setOpening(continuity)}
              >
                {opening ? "打开中…" : "打开原引用"}
              </button>
              <ContinuityControls
                study={study}
                value={opening}
                autoSave={!!opening}
                quiet
                onSaved={() => {
                  setOpening(null);
                  navigate();
                }}
              />
            </>
          )}
        </>
      )}
    </details>
  );
}

export function Fields({ value }: { value: unknown }): React.ReactNode {
  if (typeof value === "number") return <span>{formatNumber(value)}</span>;
  if (value === null) return <span>Unknown / not recorded</span>;
  if (Array.isArray(value))
    return (
      <ol>
        {value.map((item, i) => (
          <li key={i}>
            <Fields value={item} />
          </li>
        ))}
      </ol>
    );
  if (typeof value === "object")
    return (
      <dl>
        {Object.entries(value as Record<string, unknown>).map(([key, item]) => (
          <React.Fragment key={key}>
            <dt>{key}</dt>
            <dd>
              <Fields value={item} />
            </dd>
          </React.Fragment>
        ))}
      </dl>
    );
  return <span>{String(value)}</span>;
}
