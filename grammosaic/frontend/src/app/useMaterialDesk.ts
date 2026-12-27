import { useEffect, useRef, useState } from "react";
import type { components } from "../shared/api/generated";
import {
  workspaceApi,
  type InquiryOverview,
  type Material,
} from "../shared/api/workspace";
import type { MaterialReadingSummary } from "../shared/materials";

import type { SavedSample } from "./tableInputs";

export type ResourceTab = "variables" | "files" | "literature" | "readings" | "tables";
export type MaterialEntry = { tab: ResourceTab; serial: number };
export type MaterialUse = components["schemas"]["QuestionMaterial"];
export type MaterialQuestion = {
  id: string;
  text: string;
  uses: MaterialUse[];
  hasAnalyses?: boolean;
};
type Mode = "closed" | "below" | "full";

export function questionMaterials(
  inquiry?: InquiryOverview | null,
): MaterialQuestion[] {
  return (inquiry?.items ?? []).flatMap(({ id, content }) =>
    content.kind === "question"
      ? [{
          id, text: content.text, uses: content.material_uses ?? [],
          hasAnalyses: !!content.uses?.length,
        }]
      : [],
  );
}

/** The full library covers the current reader. Dismissing it restores the exact previous layout. */
export function useMaterialDesk() {
  const [mode, setMode] = useState<Mode>("closed");
  const prior = useRef<Exclude<Mode, "full">>("closed");
  const [entry, setEntry] = useState<MaterialEntry>();
  const [target, setTarget] = useState<{ material: Material } | { table: SavedSample }>();
  const opener = useRef<HTMLElement | null>(null);
  const full = (tab?: ResourceTab) => {
    if (mode !== "full") {
      prior.current = mode;
      const trigger = document.activeElement;
      opener.current = trigger instanceof HTMLElement && trigger.id === "workspace-resource-toggle" ? trigger : null;
    }
    if (tab) setEntry((old) => ({ tab, serial: (old?.serial ?? 0) + 1 }));
    setMode("full");
  };
  return {
    mode,
    entry,
    full,
    located: target && "material" in target ? target.material : undefined,
    locatedTable: target && "table" in target ? target.table : undefined,
    opener,
    clearLocation: () => setTarget(undefined),
    restore: () => setMode(mode === "full" ? prior.current : "closed"),
    toggle: () => setMode(mode === "closed" ? "below" : "closed"),
    leave: () => {
      if (mode === "full") setMode(prior.current);
      opener.current = null;
      setTarget(undefined);
    },
    reveal: (material: Material) => {
      setTarget({ material });
      setMode("below");
    },
    revealTable: (table: SavedSample) => {
      setTarget({ table });
      setMode("below");
    },
  };
}
export type MaterialDeskState = ReturnType<typeof useMaterialDesk>;

/** Fetch the union once. Never substitute today's adoption for an inaccessible version. */
export function useMaterialReadings(
  research: string,
  materials: Material[],
  questions: MaterialQuestion[],
  active: boolean,
  pinned: Material[] = [],
) {
  const references = new Map<
    string,
    components["schemas"]["ContentReference"]
  >();
  for (const item of pinned) {
    if (item.adoption) references.set(item.adoption.digest, item.adoption);
  }
  if (active) {
    for (const material of materials) {
      if (material.adoption)
        references.set(material.adoption.digest, material.adoption);
    }
    for (const question of questions) {
      for (const use of question.uses)
        references.set(use.adoption.digest, use.adoption);
    }
  }
  // Names can change independently of a scientific adoption. Resolve them locally.
  const key = JSON.stringify([...references.values()]);
  const [attempt, setAttempt] = useState(0);
  const [saved, setSaved] = useState<{
    research: string;
    key: string;
    error?: string;
    values?: MaterialReadingSummary[];
  }>();
  useEffect(() => {
    if (
      key === "[]" ||
      (saved?.key === key && saved.research === research && !saved.error)
    )
      return;
    const request = new AbortController();
    workspaceApi
      .materialReadings(research, JSON.parse(key), request.signal)
      .then(
        (values) => {
          if (!request.signal.aborted) setSaved({ research, key, values });
        },
        (error) => {
          if (!request.signal.aborted)
            setSaved({ research, key, error: error.message });
        },
      );
    return () => request.abort();
  }, [research, key, attempt]);
  const rows =
    saved?.research === research && saved.key === key ? saved : undefined;
  const current = new Map(materials.map((m) => [m.id, m.name]));
  const values = new Map<string, MaterialReadingSummary>();
  for (const row of rows?.values ?? []) {
    const { material } = row;
    if (material.adoption)
      values.set(material.adoption.digest, {
        ...row,
        material: {
          ...material,
          name: current.get(material.id) ?? material.name,
        },
      });
  }
  return {
    values,
    pending: !!references.size && !rows,
    error: rows?.error,
    retry: () => {
      setSaved(undefined);
      setAttempt((n) => n + 1);
    },
  };
}
