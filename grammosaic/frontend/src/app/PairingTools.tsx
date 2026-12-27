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
  const pick =
    options.find(({ old }) => old.id === oldId) ??
    options.find((o) => o.candidates.length) ??
    options[0];
  const next = pick?.candidates.find((m) => m.id === newId);
  return (
    <div className="pairing-tools">
      <div>
        <span>
          沿用
          {query.matching_language_source
            ? databaseName(query.matching_language_source)
            : ""}
          的
          <ResearchElement
            researchId={research}
            reference={{ kind: "common_sample", sample_ref: ref.sample_ref }}
            label={ref.scenario_ref ? "备选配对" : "原配对表"}
          />
        </span>
        <span>换测量后重新核对取值，缺值时保留原对应。</span>
        <button
          type="button"
          className="text-button"
          onClick={() => setEditing(!editing)}
          aria-expanded={editing}
        >
          {editing ? "收起" : "替换测量"}
        </button>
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
            {options.map(({ old }) => (
              <option key={old.id} value={old.id}>
                {itemTitle(old)}
              </option>
            ))}
          </select>
          <span>换为</span>
          {pick.candidates.length ? (
            <>
              <select
                value={next?.id ?? ""}
                aria-label="新测量"
                onChange={(e) => chooseNew(e.target.value)}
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
            </>
          ) : (
            <span>
              请先在研究中加入其他
              {pick.old.scope.kind === "language" ? "语言" : "社会"}测量。
            </span>
          )}
        </div>
      )}
    </div>
  );
}
