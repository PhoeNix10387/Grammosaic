import { useState } from "react";
import { ResearchElement } from "../shared/ResearchElement";
import type { Material } from "../shared/api/workspace";
import {
  databaseName,
  materialLimits,
  sourceNumber,
} from "../shared/materials";
import type { ExplorationReference } from "./explorationPages";

function itemTitle(m: Material) {
  return [sourceNumber(m.measurement.id), m.name, materialLimits(m)]
    .filter(Boolean)
    .join("　");
}

export function PairingTools({
  research,
  reference,
  current,
  available,
  replace,
  release,
}: {
  research: string;
  reference: ExplorationReference;
  current: Material[];
  available: Material[];
  replace: (id: string, next: Material) => void;
  release: (next: ExplorationReference) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [oldId, chooseOld] = useState("");
  const [newId, chooseNew] = useState("");
  const { query } = reference;
  const ref = query.pairing_from!;
  const options = current.map((old) => ({
    old,
    candidates: available.filter(
      (m) =>
        m.scope.kind === old.scope.kind &&
        !query.variables.includes(m.id) &&
        (!query.matching_language_source ||
          [...current.filter((i) => i.id !== old.id), m].some(
            (i) =>
              i.measurement.id.split(":")[0] === query.matching_language_source,
          )),
    ),
  }));
  const eligible = options.filter((option) => option.candidates.length);
  const pick = eligible.find(({ old }) => old.id === oldId) ?? eligible[0];
  const next =
    pick?.old.id === oldId
      ? pick.candidates.find((m) => m.id === newId)
      : undefined;
  return (
    <div className="pairing-tools">
      <div>
        <span>
          沿用
          {query.matching_language_source &&
            databaseName(query.matching_language_source) + " 的"}
          <ResearchElement
            researchId={research}
            reference={{ kind: "common_sample", sample_ref: ref.sample_ref }}
            label="原配对表"
          />
          {ref.scenario_ref && "的备选配对"}
        </span>
        {pick ? (
          <>
            <span>换测量后重新核对取值，缺值时保留原对应。</span>
            <button
              type="button"
              className="text-button"
              onClick={() => setEditing(!editing)}
              aria-expanded={editing}
            >
              {editing ? "收起替换" : "替换测量"}
            </button>
          </>
        ) : (
          <span>要替换测量，请先加入同类测量并保留原参照库。</span>
        )}
        <button
          type="button"
          className="text-button"
          onClick={() =>
            release({
              kind: "exploration",
              query: {
                ...query,
                pairing_from: null,
                offset: 0,
                sample_variables: null,
              },
              reading: { view: "distribution" },
            })
          }
        >
          取消沿用
        </button>
      </div>
      {editing && pick && (
        <div>
          <select
            value={pick.old.id}
            aria-label="原测量"
            onChange={(e) => {
              chooseOld(e.target.value);
              chooseNew("");
            }}
          >
            {options.map(({ old, candidates }) => (
              <option key={old.id} value={old.id} disabled={!candidates.length}>
                {itemTitle(old)}
                {!candidates.length && "（暂无可换测量）"}
              </option>
            ))}
          </select>
          <span>换为</span>
          <select
            value={next?.id ?? ""}
            aria-label="新测量"
            onChange={(e) => {
              chooseOld(pick.old.id);
              chooseNew(e.target.value);
            }}
          >
            <option value="">请选择同类测量</option>
            {pick.candidates.map((m) => (
              <option key={m.id} value={m.id}>
                {itemTitle(m)}
              </option>
            ))}
          </select>
          <button
            type="button"
            disabled={!next}
            className="text-button"
            onClick={() => {
              if (next) {
                replace(pick.old.id, next);
                chooseOld("");
                chooseNew("");
                setEditing(false);
              }
            }}
          >
            替换
          </button>
        </div>
      )}
    </div>
  );
}
