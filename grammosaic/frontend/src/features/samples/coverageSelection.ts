import type { components } from "../../shared/api/generated";
import type { ExplorationResult } from "../../shared/api/workspace";
import { formatNumber } from "../../shared/formatNumber";
import { explorationCoverageColumnId } from "./explorationColumns";
import { languageEntries } from "./sampleReasons";

export type GroupCoverageSelection = components["schemas"]["CoverageSelection"];
type Summary = NonNullable<ExplorationResult["descriptive"]>;
type Row = NonNullable<Summary["grouped_coverage"]>[number]["rows"][number];

// Several sites may support one unit. Grouped counts alone don't establish rank.
export function coverageBucket(
  row: Row,
  cell: Row["cells"][number],
  status: GroupCoverageSelection["status"],
) {
  if (status === "candidate")
    return { count: row.candidate_count, indices: row.candidate_site_indices };
  if (status === "not_common")
    return {
      count:
        cell.unavailable_count +
        cell.unresolved_count +
        (cell.excluded_by_selection_count ?? 0),
      indices: [
        ...cell.unavailable_site_indices,
        ...cell.unresolved_site_indices,
        ...(cell.excluded_by_selection_site_indices ?? []),
      ],
    };
  return {
    count: cell[`${status}_count`] ?? 0,
    indices: cell[`${status}_site_indices`] ?? [],
  };
}

export function selectedBucket(
  value: Summary | undefined,
  selection: GroupCoverageSelection,
) {
  const group = value?.grouped_coverage?.find(
    (item) => item.dimension === selection.dimension,
  );
  const row = group?.rows.find((item) => item.key === selection.group_key);
  const id = explorationCoverageColumnId(selection);
  const cell = row?.cells.find(
    (item) => explorationCoverageColumnId(item) === id,
  );
  if (!group || !row || !cell) return;
  return {
    ...coverageBucket(row, cell, selection.status),
    unit: group.unit,
    group: row.label,
  };
}

export const coverageStates = {
  usable: "可用",
  unavailable: "未可用",
  unresolved: "未确定",
  excluded_by_selection: "未纳入",
};

type Bucket = Pick<NonNullable<ReturnType<typeof selectedBucket>>, "count" | "unit" | "group">;

export function coverageAmount(bucket: Pick<Bucket, "unit" | "count">) {
  return bucket.unit === "language"
    ? languageEntries(bucket.count)
    : `${formatNumber(bucket.count)} 个社会`;
}

export function coverageSelectionLabel(
  value: Summary | undefined,
  selection: GroupCoverageSelection,
  name: (id: string) => string,
) {
  return coverageBucketLabel(selectedBucket(value, selection), selection, name);
}

export function coverageBucketLabel(
  bucket: Bucket | undefined,
  selection: GroupCoverageSelection,
  name: (id: string) => string,
) {
  const size = bucket ? coverageAmount(bucket) : "";
  const group = bucket?.group ?? "所选组别";
  const id = explorationCoverageColumnId(selection);
  const { status } = selection;
  if (status === "candidate") return `候选 ${size}（${group}）`;
  if (status === "not_common") return `${size}未进入共同样本（${group}）`;
  if (!id && status === "usable") return `共同样本 ${size}（${group}）`;
  return `${coverageStates[status]} ${size}（${group}，${id ? name(id) : "全部变量共同可用"}）`;
}
