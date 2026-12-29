// @vitest-environment jsdom
import { useState } from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { ExplorationResult } from "../../shared/api/workspace";
import { GroupCoverageView } from "./GroupCoverageView";
import { coverageSelectionLabel, type GroupCoverageSelection } from "./coverageSelection";
import { MissingPatternView } from "./MissingPatternView";
afterEach(cleanup);
type Summary = NonNullable<ExplorationResult["descriptive"]>;
const cell = (id: string | null) => ({
  variable_id: id,
  usable_count: 1,
  unavailable_count: 1,
  unresolved_count: 1,
  usable_site_indices: [0],
  unavailable_site_indices: [1],
  unresolved_site_indices: [2],
});
const summary = {
  sample_variables: ["v1", "v2", "v3", "v4"],
  sample_sites: [
    { object_keys: ["language:l1", "society:s1"] },
    { object_keys: ["language:l1", "society:s2"] },
    { object_keys: ["language:l3", "society:s3"] },
  ],
  grouped_coverage: [
    {
      dimension: "family",
      unit: "language",
      rows: Array.from({ length: 9 }, (_, index) => ({
        key: `f${index}`,
        label: `语系${index}`,
        candidate_count: 3,
        common_count: 1,
        candidate_site_indices: [0, 1, 2],
        cells: ["v1", "v2", "v3", "v4", null].map(cell),
      })),
    },
    {
      dimension: "area",
      unit: "society",
      rows: [
        {
          key: null,
          label: "未知 Area",
          candidate_count: 0,
          common_count: 0,
          candidate_site_indices: [],
          cells: ["v1", "v2", "v3", "v4", null].map((id) => ({
            ...cell(id),
            usable_count: 0,
            unavailable_count: 0,
            unresolved_count: 0,
            usable_site_indices: [],
            unavailable_site_indices: [],
            unresolved_site_indices: [],
          })),
        },
      ],
    },
  ],
} as unknown as Summary;
it.each([
  ["candidate", "候选 3"],
  ["not_common", "未进入 2"],
] as const)("reopens %s in the comparison with its group selected", (status, button) => {
  render(
    <MissingPatternView
      value={{ ...summary, missing_patterns: [], variables: [] }}
      name={(id) => id}
      unitLabel={(unit) => unit}
      recordUnit={() => "原记录"}
      selectedCoverage={{ dimension: "family", group_key: "f8", status }}
    />,
  );
  const row = screen.getByRole("row", { name: /语系8/ });
  expect(within(row).getByRole("button", { name: button, pressed: true })).toBeTruthy();
});

it("distinguishes the selected subset and exact material column in selection labels", () => {
  const cell = { dimension: "family", group_key: "f8" } as const;
  expect(coverageSelectionLabel(summary, { ...cell, status: "not_common" }, String))
    .toBe("2 个语言侧对象未进入共同样本（语系8）");
  expect(coverageSelectionLabel(summary, {
    ...cell, status: "unavailable", column_id: "v4", variable_id: "X",
  }, String)).toBe("未可用 1 个语言侧对象（语系8，v4）");
});

it("keeps the source variable and the selected reading distinct across status changes", () => {
  const group = summary.grouped_coverage![0];
  const columns = ["first", "second"];
  const value = {
    ...summary, sample_variables: ["X", "X"], sample_column_ids: columns,
    grouped_coverage: [{ ...group, rows: [{
      ...group.rows[0],
      cells:[...columns.map(column_id => ({ ...cell("X"), column_id })),cell(null)],
    }] }],
  } as Summary;
  const changed = vi.fn();
  render(<GroupCoverageView value={value} name={String} onSelection={changed} />);
  fireEvent.click(screen.getByRole("button",{name:/语系0 .* second/}));
  fireEvent.click(screen.getByRole("button",{name:"未可用 1"}));
  expect(changed).toHaveBeenLastCalledWith(["language:l1", "society:s2"], {
    dimension:"family", group_key:"f0", column_id:"second", variable_id:"X", status:"unavailable",
  });
});

it("labels a group by the counted units even when there are several supporting links", () => {
  const family = summary.grouped_coverage![0];
  const row = family.rows[0];
  const shared = {
    ...summary, grouped_coverage: [{ ...family, rows: [{
      ...row, candidate_count: 2, cells: row.cells.map(item => ({
        ...item, unavailable_count: 0, unavailable_site_indices: [],
        unresolved_count: 1, unresolved_site_indices: [1, 2],
      })),
    }] }],
  };
  const group = { dimension: "family", group_key: row.key } as const;
  expect(coverageSelectionLabel(shared, { ...group, status: "candidate" }, String))
    .toBe("候选 2 个语言侧对象（语系0）");
  expect(coverageSelectionLabel(shared, { ...group, status: "not_common" }, String))
    .toBe("1 个语言侧对象未进入共同样本（语系0）");
  expect(coverageSelectionLabel(summary, { dimension: "area", group_key: null, status: "usable" }, String))
    .toBe("共同样本 0 个社会（未知 Area）");
});

it("expands details immediately below the selected row and never under a different filtered group", () => {
  render(<GroupCoverageView value={summary} name={String} onSelection={vi.fn()} />);
  const cell = screen.getByRole("button", {name: "语系0 · v1：可用 1 / 3"});
  fireEvent.click(cell);
  const detail = screen.getByRole("button", {name: "未可用 1"});
  expect(cell.closest("tr")!.nextElementSibling?.contains(detail)).toBe(true);
  fireEvent.change(screen.getByRole("textbox", {name: "查找覆盖组别"}), {target: {value: "语系2"}});
  expect(screen.queryByRole("button", {name: "未可用 1"})).toBeNull();
});

it("selects only the supporting connections and preserves bucket meaning", () => {
  const onSelection = vi.fn();
  render(
    <GroupCoverageView
      value={summary}
      name={(id) => `测量${id}`}
      onSelection={onSelection}
      selectedObjects={["language:l1", "society:s1"]}
    />,
  );
  const button = screen.getByRole("button", {
    name: "语系0 · 测量v1：可用 1 / 3",
  });
  expect(button.getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(button);
  expect(onSelection).toHaveBeenLastCalledWith(["language:l1", "society:s1"], {
    dimension: "family",
    group_key: "f0",
    variable_id: "v1",
    status: "usable",
  });
  fireEvent.click(screen.getByRole("button", { name: "未可用 1" }));
  expect(onSelection).toHaveBeenLastCalledWith(
    ["language:l1", "society:s2"],
    expect.objectContaining({ status: "unavailable" }),
  );
});
it("pages readable groups and variables, searches and retains zero-denominator unknown groups", () => {
  render(<GroupCoverageView value={summary} name={(id) => id} />);
  expect(screen.queryByRole("button", { name: /语系8 · v1/ })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "覆盖组别下一页" }));
  expect(screen.getByRole("button", { name: /语系8 · v1/ })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "覆盖变量下一页" }));
  expect(screen.getByRole("columnheader", { name: "v4" })).toBeTruthy();
  expect(screen.getByRole("columnheader", { name: "共同" })).toBeTruthy();
  fireEvent.change(screen.getByRole("textbox", { name: "查找覆盖组别" }), {
    target: { value: "语系2" },
  });
  expect(screen.getByRole("button", { name: /语系2 · v4/ })).toBeTruthy();
  fireEvent.change(screen.getByRole("textbox", { name: "查找覆盖组别" }), {
    target: { value: "" },
  });
  fireEvent.change(screen.getByRole("combobox", { name: "覆盖分组" }), {
    target: { value: "area" },
  });
  expect(screen.getByText(/各组以候选社会数为分母/)).toBeTruthy();
  expect(screen.getByText("未知 Area")).toBeTruthy();
  expect(screen.getAllByText(/—/).length).toBeGreaterThan(0);
});
it("selects not-common buckets rather than subtracting shared language keys", () => {
  const onSelection = vi.fn();
  render(
    <GroupCoverageView
      value={summary}
      name={(id) => id}
      mode="sample"
      onSelection={onSelection}
    />,
  );
  fireEvent.click(screen.getAllByRole("button", { name: "未进入 2" })[0]);
  expect(onSelection).toHaveBeenLastCalledWith(
    ["language:l1", "society:s2", "language:l3", "society:s3"],
    {
      dimension: "family",
      group_key: "f0",
      variable_id: null,
      status: "not_common",
    },
  );
});
it("keeps both bars on the full dimension scale after filtering and selects their saved members", () => {
  const family = summary.grouped_coverage![0];
  const small = {
    ...family.rows[0],
    key: "small-group",
    label: "另一语系",
    candidate_count: 1,
    candidate_site_indices: [0],
    cells: family.rows[0].cells.map((item) => ({
      ...item,
      unavailable_count: 0,
      unresolved_count: 0,
      unavailable_site_indices: [],
      unresolved_site_indices: [],
    })),
  };
  const onSelection = vi.fn();
  render(
    <GroupCoverageView
      value={{
        ...summary,
        grouped_coverage: [{ ...family, rows: [...family.rows, small] }],
      }}
      name={(id) => id}
      mode="sample"
      onSelection={onSelection}
    />,
  );
  fireEvent.change(screen.getByRole("combobox", { name: "覆盖排序" }), {
    target: { value: "candidate" },
  });
  expect(screen.queryByRole("rowheader", { name: /另一语系/ })).toBeNull();
  fireEvent.change(screen.getByRole("textbox", { name: "查找覆盖组别" }), {
    target: { value: " SMALL-GROUP " },
  });
  const row = within(screen.getByRole("row", { name: /另一语系/ }));
  const candidate = row.getByRole("button", { name: "候选 1" });
  const common = row.getByRole("button", { name: "共同 1" });
  const barWidth = (button: HTMLElement) =>
    Number.parseFloat(
      button.querySelector<HTMLElement>("[style]")!.style.width,
    );
  expect(barWidth(candidate)).toBeCloseTo(100 / 3);
  expect(barWidth(common)).toBeCloseTo(100 / 3);
  fireEvent.click(candidate);
  fireEvent.click(common);
  expect(onSelection).toHaveBeenNthCalledWith(
    1,
    ["language:l1", "society:s1"],
    {
      dimension: "family",
      group_key: "small-group",
      variable_id: null,
      status: "candidate",
    },
  );
  expect(onSelection).toHaveBeenNthCalledWith(
    2,
    ["language:l1", "society:s1"],
    {
      dimension: "family",
      group_key: "small-group",
      variable_id: null,
      status: "usable",
    },
  );
});
it("restores the exact coverage coordinate and permits empty buckets", () => {
  const onSelection = vi.fn();
  const view = render(
    <GroupCoverageView
      value={summary}
      name={(id) => id}
      selectedCoverage={{
        dimension: "family",
        group_key: "f8",
        variable_id: "v4",
        status: "usable",
      }}
      onSelection={onSelection}
    />,
  );
  expect(
    screen
      .getByRole("button", { name: "语系8 · v4：可用 1 / 3" })
      .getAttribute("aria-pressed"),
  ).toBe("true");
  expect(
    screen
      .getByRole("button", { name: "语系8 · 共同：可用 1 / 3" })
      .getAttribute("aria-pressed"),
  ).toBe("false");
  view.rerender(
    <GroupCoverageView
      value={summary}
      name={(id) => id}
      selectedCoverage={{
        dimension: "area",
        group_key: null,
        variable_id: null,
        status: "usable",
      }}
      onSelection={onSelection}
    />,
  );
  fireEvent.click(
    screen.getByRole("button", { name: "未知 Area · 共同：可用 0 / 0" }),
  );
  expect(onSelection).toHaveBeenLastCalledWith([], {
    dimension: "area",
    group_key: null,
    variable_id: null,
    status: "usable",
  });
  expect(
    screen.getByRole("button", { name: "可用 0" }).hasAttribute("disabled"),
  ).toBe(false);
});

it("keeps local search and sort while controlled selection echoes and restores bucket details", () => {
  function Controlled() {
    const [selection, setSelection] = useState<
      GroupCoverageSelection | null
    >(null);
    return (
      <GroupCoverageView
        value={summary}
        name={(id) => id}
        selectedCoverage={selection && { column_id: null, ...selection }}
        onSelection={(_, next) => setSelection(next)}
      />
    );
  }
  const view = render(<Controlled />);
  fireEvent.change(screen.getByRole("textbox", { name: "查找覆盖组别" }), {
    target: { value: "语系8" },
  });
  fireEvent.change(screen.getByRole("combobox", { name: "覆盖排序" }), {
    target: { value: "proportion" },
  });
  fireEvent.click(screen.getByRole("button", { name: "反转覆盖排序" }));
  fireEvent.click(
    screen.getByRole("button", { name: "语系8 · v1：可用 1 / 3" }),
  );
  fireEvent.click(screen.getByRole("button", { name: "未可用 1" }));
  // A saved reference can fill null defaults and reorder the same fields.
  view.rerender(<Controlled />);
  expect(
    (screen.getByRole("textbox", { name: "查找覆盖组别" }) as HTMLInputElement)
      .value,
  ).toBe("语系8");
  expect(
    (screen.getByRole("combobox", { name: "覆盖排序" }) as HTMLSelectElement)
      .value,
  ).toBe("proportion");
  expect(
    screen.getByRole("button", { name: "反转覆盖排序" }).textContent,
  ).toContain("升序");
  expect(
    screen
      .getByRole("button", { name: "语系8 · v1：可用 1 / 3" })
      .getAttribute("aria-pressed"),
  ).toBe("true");
  expect(
    screen
      .getByRole("button", { name: "未可用 1" })
      .getAttribute("aria-pressed"),
  ).toBe("true");
});
it("restores nonusable discussion buckets in compact details", () => {
  render(
    <GroupCoverageView
      value={summary}
      name={(id) => id}
      selectedCoverage={{
        dimension: "family",
        group_key: "f8",
        variable_id: "v4",
        status: "unresolved",
      }}
    />,
  );
  expect(
    screen
      .getByRole("button", { name: "未确定 1" })
      .getAttribute("aria-pressed"),
  ).toBe("true");
});

it("keeps category exclusions distinct and includes them in not-common selection", () => {
  const source = summary.grouped_coverage![0];
  const value = {
    ...summary,
    sample_sites: [
      ...summary.sample_sites!,
      { object_keys: ["language:l4", "society:s4"] },
    ],
    grouped_coverage: [
      {
        ...source,
        rows: [
          {
            ...source.rows[0],
            candidate_count: 4,
            candidate_site_indices: [0, 1, 2, 3],
            cells: source.rows[0].cells.map((item) => ({
              ...item,
              excluded_by_selection_count: 1,
              excluded_by_selection_site_indices: [3],
            })),
          },
        ],
      },
    ],
  } as Summary;
  const onSelection = vi.fn();
  const view = render(
    <GroupCoverageView
      value={value}
      name={(id) => id}
      onSelection={onSelection}
    />,
  );
  fireEvent.click(
    screen.getByRole("button", { name: "语系0 · v1：可用 1 / 4" }),
  );
  expect(screen.getByRole("button", { name: "未可用 1" })).toBeTruthy();
  const excluded = screen.getByRole("button", { name: "未纳入 1" });
  fireEvent.click(excluded);
  expect(onSelection).toHaveBeenLastCalledWith(["language:l4", "society:s4"], {
    dimension: "family",
    group_key: "f0",
    variable_id: "v1",
    status: "excluded_by_selection",
  });
  const strips = screen
    .getByRole("button", { name: "语系0 · v1：可用 1 / 4" })
    .querySelectorAll<HTMLElement>(".group-coverage-strip > span");
  expect(strips).toHaveLength(4);
  expect(Array.from(strips).map((item) => item.style.width)).toEqual([
    "25%",
    "25%",
    "25%",
    "25%",
  ]);
  view.rerender(
    <GroupCoverageView
      value={value}
      name={(id) => id}
      mode="sample"
      onSelection={onSelection}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "未进入 3" }));
  expect(onSelection).toHaveBeenLastCalledWith(
    [
      "language:l1",
      "society:s2",
      "language:l3",
      "society:s3",
      "language:l4",
      "society:s4",
    ],
    expect.objectContaining({ status: "not_common" }),
  );
});
