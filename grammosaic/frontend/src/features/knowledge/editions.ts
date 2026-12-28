import { useEffect, useState } from "react";
import type { components } from "../../shared/api/generated";

export type S = components["schemas"];
export type Edition = S["Reading"];
export type Summary = S["Summary"];
export type Target = S["RecordTarget"];
export const kinds = {
  observation: "观察",
  annotation: "注释",
  criterion: "判据",
  coding: "编码",
};
export const kept = {
  locations: "仅出处",
  note: "笔记和出处",
  excerpts: "笔记、出处和本版所附的原文",
};
export function base(research: string) {
  return "/researches/" + encodeURIComponent(research) + "/knowledge";
}

const event = "grammosaic:knowledge";
export function changed() {
  window.dispatchEvent(new Event(event));
  if (typeof BroadcastChannel === "function") {
    const channel = new BroadcastChannel(event);
    channel.postMessage("refresh");
    channel.close();
  }
}

export function useEditionChanges() {
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const refresh = () => setRevision((x) => x + 1);
    const channel =
      typeof BroadcastChannel === "function"
        ? new BroadcastChannel(event)
        : undefined;
    channel?.addEventListener("message", refresh);
    window.addEventListener(event, refresh);
    window.addEventListener("focus", refresh);
    return () => {
      channel?.close();
      window.removeEventListener(event, refresh);
      window.removeEventListener("focus", refresh);
    };
  }, []);
  return revision;
}
