import { useEffect, useRef, useState } from "react";
import { ApiError } from "../../shared/api/client";
import type { ResearchContinuity } from "../../shared/api/continuity";
import type { Study } from "../../shared/study";

/** Study owns receipts and serialization; this control retains the submitted value for manual retry. */
export function ContinuityControls({
  study,
  value,
  onSaved,
  label = "保存草稿与阅读位置",
  autoSave = false,
  followChanges = false,
  quiet = false,
}: {
  study: Study;
  value: ResearchContinuity | null;
  onSaved?: () => void;
  label?: string;
  autoSave?: boolean;
  followChanges?: boolean;
  quiet?: boolean;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [conflict, setConflict] = useState(false);
  const lastSavedKey = useRef<string | undefined>(undefined);
  const submitted = useRef<ResearchContinuity | null>(null);
  const guard = useRef(false);
  const alive = useRef(true);
  const latest = useRef(study);
  latest.current = study;
  const latestValue = useRef(value);
  latestValue.current = value;
  const latestSaved = useRef(onSaved);
  latestSaved.current = onSaved;
  const key = JSON.stringify(value);
  useEffect(() => {
    setSaved(false);
  }, [key]);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  const save = async () => {
    if (guard.current || study.commandBusy || (!submitted.current && !value))
      return;
    guard.current = true;
    setBusy(true);
    setError("");
    const payload = submitted.current ?? value!;
    const research = study.server.id;
    submitted.current = payload;
    try {
      if (conflict) {
        const { continuity: _continuity, ...context } = study.context;
        await study.resolve(true);
        if (!alive.current || latest.current.server.id !== research) return;
        study.updateContext(context);
      }
      await study.saveContinuity(payload);
      submitted.current = null;
      lastSavedKey.current = JSON.stringify(payload);
      if (!alive.current || latest.current.server.id !== research) return;
      setConflict(false);
      setSaved(JSON.stringify(payload) === JSON.stringify(latestValue.current));
      if (JSON.stringify(payload) === JSON.stringify(latestValue.current))
        latestSaved.current?.();
      else if (!followChanges)
        setError("原提交已确认；之后的编辑仍在本页，请再保存当前内容。");
    } catch (e) {
      if (!alive.current || latest.current.server.id !== research) return;
      if (e instanceof ApiError && e.status >= 400 && e.status < 500)
        submitted.current = null;
      setConflict(e instanceof ApiError && e.status === 409);
      setError(e instanceof Error ? e.message : "保存失败，当前内容保留。");
    } finally {
      guard.current = false;
      if (alive.current) setBusy(false);
    }
  };
  useEffect(() => {
    if (
      autoSave &&
      !study.commandBusy &&
      !busy &&
      !error &&
      !submitted.current &&
      lastSavedKey.current !== key
    )
      void save();
  }, [autoSave, followChanges ? key : null, busy, study.commandBusy]);
  return (
    <div className="continuity-controls" aria-busy={busy}>
      {(!quiet || error) && (
        <button
          disabled={busy || study.commandBusy || !value}
          onClick={() => void save()}
        >
          {busy
            ? "保存中…"
            : submitted.current
              ? "重试保存"
              : conflict
                ? "保留编辑并重试保存"
                : label}
        </button>
      )}
      {!quiet && saved && <span role="status">已保存</span>}
      {error && <p role="alert">{error} 当前编辑保留。</p>}
    </div>
  );
}
