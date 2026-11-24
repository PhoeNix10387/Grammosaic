import { useState } from "react";
import { workspaceApi } from "../../shared/api/workspace";
import type { Study } from "../../shared/study";
import { Icon } from "../../shared/Icon";

export function SaveLiterature({
  study,
  material,
}: {
  study: Study;
  material: { work_id: string; release: string };
}) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const saved = study.server.literature?.some(
    (item) => item.work_id === material.work_id,
  );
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
            await workspaceApi.addLiterature(study.server.id, {
              work_id: material.work_id,
              release: material.release,
            });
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
