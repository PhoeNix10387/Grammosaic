// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { codeApi, type ScientificReading } from "../../shared/api/code";
import {
  canShowCompletionEvidence,
  CompletionEvidence,
} from "./CompletionEvidence";
import { ScientificDetail } from "./ScientificDetail";
import { CompletionComparison } from "./CompletionComparison";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});
const source = {
  role: "original",
  run_id: "r",
  artifact_name: "summary.json",
  sha256: "s",
};
const item: ScientificReading["items"][number] = {
  source,
  position: 0,
  kind: "society_completion",
  key: "s",
  label: "供体",
  references: [],
  diagnostics: [],
  fields: {},
  values: { eligible: 3, observed: 2, missing: 1, completed_sets: 2 },
  relations: [
    ["frame", "frame.csv"],
    ["design", "design.json"],
    ["imputations", "a.csv"],
    ["imputations", "b.csv"],
  ].map(([role, artifact_name]) => ({ ...source, role, artifact_name })),
};
function mockTables(donor = "y") {
  const header =
    "repetition,original_row,unit_id,imputed_value,donor_original_row,donor_unit\n";
  const files: Record<string, string> = {
    "frame.csv": "society,label,value\nx,排除,1\ny,甲,0\nz,乙,\na,丙,1\n",
    "design.json": JSON.stringify({
      key: "society",
      target: "value",
      exclusions: { x: "excluded" },
    }),
    "a.csv": header + "1,2,z,0,1," + donor + "\n",
    "b.csv": header + "2,2,z,1,3,a\n",
  };
  vi.spyOn(codeApi, "text").mockImplementation(
    async (url) => files[url.split("/").at(-1)!],
  );
}
it("draws a threshold only when it was saved for the whole comparison", () => {
  const estimates = (other?: number) => [0.6, other].map((threshold, i) => ({
    ...item, key: "m" + i, point_status: "reported" as const, unit: "比例",
    values: {point: i === 0 ? 0.4 : 0.8, ...(threshold == null ? {} : {threshold})},
  }));
  const panel = (items: typeof item[]) =>
    <CompletionComparison items={items} filtered={items} onSelect={vi.fn()}
      withIntervals={false} setWithIntervals={vi.fn()}/>;
  const view = render(panel(estimates(0.6)));
  expect(screen.getByText("界值 60.00%")).toBeTruthy();
  expect(view.container.querySelectorAll(".completion-threshold")).toHaveLength(2);
  view.rerender(panel(estimates(0.5)));
  expect(screen.queryByText(/界值/)).toBeNull();
  view.rerender(panel(estimates()));
  expect(screen.queryByText(/界值/)).toBeNull();
});

it("keeps observed and possible shares apart and displays the saved threshold and both counts", () => {
  const { container } = render(
    <ScientificDetail
      item={{
        ...item,
        values: {
          eligible: 10,
          observed: 7,
          observed_events: 4,
          observed_share: 4 / 7,
          possible_min: 0.4,
          possible_max: 0.7,
          threshold: 0.6,
          to_reach: 2,
          to_exceed: 3,
        },
      }}
    />,
  );
  const summary = container.querySelector(".completion-limits")!.textContent;
  expect(summary).toContain("4 / 7");
  expect(summary).toContain("57.14%");
  expect(summary).toContain("40.00% 至 70.00%");
  expect(summary).toMatch(/60.00%.*达到.*2 例.*严格超过.*3 例/);
});
it("follows the original and donor indices across saved tables without reindexing filtered rows", async () => {
  mockTables();
  const onReference = vi.fn();
  render(
    <CompletionEvidence
      item={item}
      researchId="r"
      close={vi.fn()}
      onReference={onReference}
    />,
  );
  fireEvent.click(await screen.findByText("乙（第 3 行）"));
  expect(onReference).toHaveBeenLastCalledWith(
    expect.objectContaining({ artifact_name: "frame.csv", row_indices: [2] }),
  );
  fireEvent.click(screen.getByText("甲（第 2 行）"));
  expect(onReference).toHaveBeenLastCalledWith(
    expect.objectContaining({ artifact_name: "frame.csv", row_indices: [1] }),
  );
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "2" } });
  expect(screen.getByText("丙（第 4 行）")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "1" }));
  expect(onReference).toHaveBeenLastCalledWith(
    expect.objectContaining({ artifact_name: "b.csv", row_indices: [0] }),
  );
  fireEvent.click(screen.getByRole("button", { name: "实测 2" }));
  expect(screen.queryByText("乙（第 3 行）")).toBeNull();
  expect(screen.queryByText(/排除/)).toBeNull();
  expect(screen.getByText("0")).toBeTruthy();
});
it("does not join conflicting identifiers or invent missing sources", async () => {
  expect(
    canShowCompletionEvidence({
      ...item,
      relations: item.relations.slice(0, 2),
    }),
  ).toBe(false);
  mockTables("a");
  render(<CompletionEvidence item={item} researchId="r" close={vi.fn()} />);
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.queryByText("甲（第 2 行）")).toBeNull();
});
