import { useState } from "react";
import { memberLists, type ListSummary } from "../shared/api/memberLists";
import { useObjectRead } from "../shared/useObjectRead";

export type ListTitle = Pick<
  ListSummary,
  "ref" | "title" | "edition" | "count"
>;

// An edition is immutable. Keep only the title fields when following a list,
// and load one directory for pages restored without a preceding list read.
export function useMemberListTitles(research: string, refs: string[]) {
  const [opened, setOpened] = useState(() => ({
    research,
    titles: new Map<string, ListTitle>(),
  }));
  const known = opened.research === research ? opened.titles : undefined;
  const missing = [...new Set(refs.filter((ref) => !known?.has(ref)))].sort();
  const directory = useObjectRead(
    missing.length ? research : null,
    memberLists(research).all,
    JSON.stringify(missing),
    { reuseCompleted: true },
  );
  return {
    get(ref?: string | null) {
      if (!ref) return undefined;
      return (
        known?.get(ref) ?? directory.value?.find((item) => item.ref === ref)
      );
    },
    remember({ ref, title, edition, count }: ListTitle) {
      setOpened((previous) => {
        const titles = new Map(
          previous.research === research ? previous.titles : [],
        );
        titles.set(ref, { ref, title, edition, count });
        return { research, titles };
      });
    },
  };
}
