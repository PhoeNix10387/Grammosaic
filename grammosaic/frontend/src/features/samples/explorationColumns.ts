/** A material column is an observation identity; its measurement remains provenance. */
export function explorationColumnId(item: {
  column_id?: string | null;
  variable_id: string;
}): string {
  return item.column_id ?? item.variable_id;
}

export function explorationCoverageColumnId(
  item:
    | { column_id?: string | null; variable_id?: string | null }
    | null
    | undefined,
): string | null {
  return item?.column_id ?? item?.variable_id ?? null;
}
