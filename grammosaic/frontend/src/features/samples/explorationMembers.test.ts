import { expect, it } from "vitest";
import type { ExplorationResult } from "../../shared/api/workspace";
import { columnMembers } from "./explorationMembers";

it("checks unique originals against the complete distribution without merging a shared language code", () => {
  const row = (object_key: string, value: string) => ({
    object_key,
    value,
    column_id: "order",
    variable_id: "wals:87A",
    glottocode: "misi1242",
    unit_usable: true,
    status: "usable",
  });
  const data = {
    offset: 0,
    total: 4,
    has_more: false,
    observations: [
      row("wals:mhl", "87A-2"),
      row("wals:msg", "87A-1"),
      row("duplicate", "87A-1"),
      row("duplicate", "87A-2"),
    ],
    descriptive: {
      variables: [
        {
          column_id: "order",
          valid_units: 2,
          excluded_units: 1,
          categories: [
            { code: "87A-1", weight: 1 },
            { code: "87A-2", weight: 1 },
          ],
        },
      ],
    },
  } as unknown as ExplorationResult;
  const column = columnMembers(data).get("order")!;
  expect(column.categories.get("87A-2")).toEqual(["wals:mhl"]);
  expect(column.categories.get("87A-1")).toEqual(["wals:msg"]);
  expect([...column.excluded]).toEqual(["duplicate"]);
  expect(columnMembers({ ...data, has_more: true }).size).toBe(0);
  data.descriptive.variables[0].valid_units++;
  expect(columnMembers(data).size).toBe(0);
});
