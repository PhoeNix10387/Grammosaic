import { useMemo, useCallback } from "react";
import { codeApi, type ReadTablePage } from "../../shared/api/code";
import { filesApi } from "../../shared/api/files";
import { useObjectRead } from "../../shared/useObjectRead";
import type { LoadOriginal } from "../evidence/OriginalValue";

// A row index always addresses the original data record. A page offset only
// describes its position in a particular view, never a script or citation.
export const PAGE_ROWS = 60;

export function useTablePage(
  research: string | undefined,
  run: string | undefined,
  name: string,
  query: ReadTablePage | undefined,
  uploadId?: string,
) {
  const load = useCallback((body: ReadTablePage, signal: AbortSignal) => uploadId
    ? filesApi.table(research!, uploadId, body, signal)
    : codeApi.table(research!, run!, name, body, signal), [research, uploadId, run, name]);
  const read = useObjectRead(query && research && (uploadId || run)
    ? JSON.stringify([research, run, uploadId, name, query]) : null,
    async signal => {
      const page = await load(query!, signal);
      const specified = query!.row_indices;
      const expected = specified && !query!.order && !query!.search && !query!.pairing_status &&
        specified.slice(page.offset, page.offset + query!.limit);
      if (page.sha256 !== query!.sha256 || page.offset !== query!.offset ||
          page.row_indices.length !== page.rows.length ||
          expected && (expected.length !== page.rows.length || expected.some((index, i) => page.row_indices[i] !== index)))
        throw new Error("数表版本或位置已改变，请重新打开。");
      return page;
    });
  const page = read.value;
  const loaders = useMemo(() => {
    if (!page?.deferred.length) return;
    const byRow = new Map<number, Map<number, LoadOriginal>>();
    for (const {row_index, column} of page.deferred) {
      let cells = byRow.get(row_index);
      if (!cells) {
        cells = new Map();
        byRow.set(row_index, cells);
      }
      cells.set(column, async signal => {
        const full = await load({
          sha256: page.sha256, offset: 0, limit: 1, search: "", exact: true, row_indices: [row_index],
        }, signal);
        const value = full.rows[0]?.[column];
        if (full.sha256 !== page.sha256 || full.row_indices[0] !== row_index ||
            value === undefined || full.deferred.length)
          throw new Error("无法确认完整原值，请重新打开数表。");
        return value;
      });
    }
    return byRow;
  }, [page, load]);
  return { read, page, loaders };
}
