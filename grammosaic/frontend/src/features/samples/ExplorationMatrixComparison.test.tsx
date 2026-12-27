// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import type { ExplorationResult } from "../../shared/api/workspace";
import { ExplorationDescription } from "./ExplorationDescription";

beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
});
afterEach(cleanup);

it("keeps the actual candidate positions of joint points when a missing site precedes them", () => {
  const data = summary(1);
  const points = ["first", "second"].map((key, i) => ({
    language_key: key,
    society_key: null,
    weight: 1,
    values: { A: i ? "a2" : "a1", B: "b1" },
    observation_ids: { A: key, B: key },
    object_keys: { A: key, B: key },
  }));
  const sites = ["missing", "first", "second"].map((key, i) => ({
    language_key: key,
    society_key: null,
    common_usable: i > 0,
    object_keys: [key],
    name: key,
    longitude: null,
    latitude: null,
    complete_societies: null,
    weight: i > 0 ? 1 : null,
  }));
  const selected = vi.fn();
  const value = {
    ...data,
    sample_sites: sites,
    candidate_units: 3,
    pair: { ...data.pair!, points },
  };
  render(
    <ExplorationDescription
      value={value}
      name={(id) => id}
      onPairSelection={selected}
      selectedObjects={["second"]}
      siteIndices={[2]}
    />,
  );
  const cell = screen.getByRole("button", { name: /选择 a2 × b1/ });
  expect(cell.getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(cell);
  expect(selected).toHaveBeenCalledWith(["second"], [2]);
});

function summary(columns: number) {
  const total = columns * 2;
  return {
    variables: ["A", "B"].map((variable_id) => ({
      variable_id,
      kind: "nominal",
    })),
    sample_variables: ["A", "B"],
    basis: "language_equal",
    candidate_unit: "original_language",
    common_units: total,
    candidate_units: total,
    total_weight: total,
    pair: {
      kind: "category_category",
      variables: ["A", "B"],
      points: [],
      cells: ["a1", "a2"].flatMap((row) =>
        Array.from({ length: columns }, (_, i) => ({
          row,
          column: `b${i + 1}`,
          weight: 1,
          joint_proportion: 1 / total,
          row_proportion: 1 / columns,
          column_proportion: 1 / 2,
        })),
      ),
    },
  } as unknown as ExplorationResult["descriptive"];
}

it("conditions both sides on the same variable when only one side has a wide matrix", () => {
  const frame = summary(5);
  render(
    <>
      {[3, 5].map((columns) => (
        <ExplorationDescription
          key={columns}
          value={summary(columns)}
          scoped
          frame={frame}
          name={(id) => id}
          matrixBase={{ value: "row", onChange: () => {} }}
        />
      ))}
    </>,
  );
  for (const side of screen.getAllByRole("region", { name: "描述性分析" })) {
    expect(within(side).getByText("行 ↓ B")).toBeTruthy();
    const cell = side.querySelector("tbody td")!;
    expect(cell.firstChild?.textContent).toBe("50%");
    expect(cell.querySelector("small")?.textContent).toBe("1 / 2");
  }
  fireEvent.click(
    screen.getAllByRole("button", { name: "联合与条件比例数值" })[0],
  );
  const details = within(screen.getByRole("dialog"));
  expect(details.getByText("行类别 · A")).toBeTruthy();
  expect(details.getByText("列类别 · B")).toBeTruthy();
  expect(details.getByText("列条件比例 · B")).toBeTruthy();
});
