import { useState } from "react";
import { workspaceApi } from "../../shared/api/workspace";
import type { Study } from "../../shared/study";
import { Icon } from "../../shared/Icon";

export function SaveLiterature({
  study,
  material,
  readings,
}: {
  study: Study;
  material: { work_id: string; release: string };
  readings?: string[];
}) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const shelf = study.server.literature ?? [];
  const missing = readings?.filter(ref => !shelf.some(item =>
    item.readings?.some(r => r.source_ref?.replace(/#\/data\/value$/, "") === ref.replace(/#\/data\/value$/, "")),
  ));
  const saved = missing
    ? missing.length === 0
    : shelf.some(item => item.work_id === material.work_id && item.release === material.release);
  return (
    <span className="literature-save">
      <button
        type="button"
        className="icon-button"
        aria-label={saved ? "已保存到文献材料" : "保存到文献材料"}
        title={saved ? "已保存到文献材料" : "保存到文献材料"}
        disabled={pending || saved}
        onClick={async () => {
          setPending(true);
          setError("");
          try {
            await study.flush();
            await workspaceApi.addLiterature(study.server.id, missing?.length
              ? {
                  source_ref: missing[0],
                  other_readings: missing.slice(1).map(source_ref => ({ source_ref })),
                }
              : { work_id: material.work_id, release: material.release });
            await study.refresh();
          } catch (reason) {
            setError(reason instanceof Error ? reason.message : String(reason));
          } finally {
            setPending(false);
          }
        }}
      >
        <Icon name={saved ? "check" : pending ? "loader" : "plus"} size={16} />
      </button>
      {error && <span role="alert">{error}</span>}
    </span>
  );
}
