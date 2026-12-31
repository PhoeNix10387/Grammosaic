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

/** Sizing the current reader never requests a new tab. The resource menu can
 * temporarily cover either size without losing its question or location. */
export function useMaterialDesk() {
  const [docked, setDocked] = useState(false);
  const [enlarged, setEnlarged] = useState(false);
  const [entry, setEntry] = useState<MaterialEntry>();
  const serial = useRef(0);
  const mode: Mode = entry || enlarged ? "full" : docked ? "below" : "closed";
  const [target, setTarget] = useState<{ material: Material } | { table: SavedSample }>();
  const opener = useRef<HTMLElement | null>(null);
  const openLibrary = (tab: ResourceTab = "variables") => {
    if (!entry) {
      const trigger = document.activeElement;
      opener.current = trigger instanceof HTMLElement && trigger.id === "workspace-resource-toggle" ? trigger : null;
    }
    setEntry({ tab, serial: ++serial.current });
  };
  const exitOverlay = () => {
    setEntry(undefined);
    setEnlarged(false);
    opener.current = null;
  };
  return {
    mode,
    docked,
    enlarged,
    entry,
    openLibrary,
    located: target && "material" in target ? target.material : undefined,
    locatedTable: target && "table" in target ? target.table : undefined,
    opener,
    clearLocation: () => setTarget(undefined),
    expand: () => setEnlarged(true),
    restore: () => entry ? setEntry(undefined) : setEnlarged(false),
    toggle: () => setDocked(open => !open),
    leave: () => {
      exitOverlay();
      setTarget(undefined);
    },
    reveal: (material: Material) => {
      exitOverlay();
      setTarget({ material });
      setDocked(true);
    },
    revealTable: (table: SavedSample) => {
      exitOverlay();
      setTarget({ table });
      setDocked(true);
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
  located?: Material,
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
    if (located?.adoption)
      references.set(located.adoption.digest, located.adoption);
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
