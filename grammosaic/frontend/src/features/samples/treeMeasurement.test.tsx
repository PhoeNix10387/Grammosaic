// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { ExplorationResult } from "../../shared/api/workspace";
import { classificationFixture } from "./__fixtures__/classification";
import {
  availabilityColors,
  sequentialColor,
} from "../../shared/scientificVisuals";
import { spatialPointColor } from "./explorationMap";
import { MeasurementGlyph, treeMeasurement } from "./treeMeasurement";
afterEach(cleanup);
function fixture(): ExplorationResult {
  const observation = (
    variable: string,
    key: string,
    value: string | number | null,
    status = "usable",
  ) => ({
    variable_id: variable,
    object_key: key,
    value,
    status,
    unit_usable: status === "usable",
    unit_observation_count: 1,
    unit:
      variable === "Y" ? "original_language_record" : "original_society_record",
  });
  const site = (language: string, society: string, common: boolean | null) => ({
    language_key: language,
    society_key: society,
    object_keys: [language, society],
    common_usable: common,
  });
  return {
    topology: classificationFixture(),
    variables: [
      { variable_id: "Y", unit: "original_language_record" },
      { variable_id: "X", unit: "original_society_record" },
      { variable_id: "Z", unit: "original_society_record" },
    ],
    observations: [
      observation("Y", "original:L0", "1"),
      observation("Y", "original:L1", null, "null_value"),
      observation("Y", "original:L2", null, "uncertain"),
      observation("Y", "original:L5", "1"),
      observation("X", "society:a", "A"),
      observation("X", "society:b", "B"),
      observation("Z", "society:a", null, "null_value"),
      observation("Z", "society:b", 4),
    ],
    descriptive: {
      sample_sites: [
        site("original:L0", "society:a", false),
        site("original:L0", "society:b", false),
      ],
      common_member_keys: [],
      variables: [
        {
          variable_id: "Y",
          kind: "nominal",
          categories: [{ code: "1", label: "Source yes" }],
        },
        {
          variable_id: "X",
          kind: "nominal",
          categories: [
            { code: "A", label: "Residence A" },
            { code: "B", label: "Residence B" },
          ],
        },
        { variable_id: "Z", kind: "continuous" },
      ],
    },
  } as unknown as ExplorationResult;
}
it("counts source identities and all missing states without selecting a first duplicate", () => {
  const data = fixture();
  const index = treeMeasurement(data);
  const summary = index.summarize(["L0", "L1", "L2", "L3"], "Y");
  expect(summary.keys).toEqual([
    "original:L0",
    "original:L1",
    "original:L2",
    "original:L3",
  ]);
  expect(summary.description).toContain(
    "Source yes 1 · 空值 1 · 来源标为不确定 1 · 无记录 1",
  );
  expect(summary.segments.map((segment) => segment.color)).toEqual([
    ...data.observations
      .slice(0, 3)
      .map((row) =>
        spatialPointColor(row, data.descriptive.variables[0], "value"),
      ),
    availabilityColors.unresolved,
  ]);
  data.observations.push({ ...data.observations[0], value: "2" });
  expect(treeMeasurement(data).summarize(["L0"], "Y").description).toContain(
    "多条原观察 1",
  );
  expect(
    treeMeasurement(data).summarize(["L0"], "Y").description,
  ).not.toContain("Source yes");
  data.observations = data.observations.slice(0, -1);
  data.observations[0].unit_observation_count = 2;
  expect(treeMeasurement(data).summarize(["L0"], "Y").description).toContain(
    "多条原观察 1",
  );
});
it("deduplicates actual social units and keeps unpaired languages outside the composition denominator", () => {
  const data = fixture();
  data.descriptive.sample_sites!.push({ ...data.descriptive.sample_sites![0] });
  const summary = treeMeasurement(data).summarize(
    ["L0", "L1", "L2", "L3"],
    "X",
  );
  expect(summary.keys).toEqual(["society:a", "society:b"]);
  expect(summary.segments.map((s) => s.count)).toEqual([1, 1]);
  expect(summary.description).toContain(
    "配对原社会 2；Residence A 1 · Residence B 1；无配对 3 语言",
  );
});
it("uses stable category codes and a variable-wide numeric range", () => {
  const data = fixture();
  data.observations.push({
    ...data.observations[7],
    object_key: "society:c",
    value: 10,
  });
  const continuous = data.descriptive.variables[2];
  continuous.numeric = { minimum: 1, maximum: 20 } as typeof continuous.numeric;
  const index = treeMeasurement(data);
  const summary = index.summarize(["L0"], "Z");
  expect(summary.bounds).toEqual([1, 20]);
  expect(summary.numbers).toEqual([4]);
  expect(summary.segments).toEqual([
    { label: "空值", count: 1, color: availabilityColors.unavailable },
    { label: "有效", count: 1, color: availabilityColors.usable },
  ]);
  const { container } = render(
    <svg>
      <MeasurementGlyph
        summary={summary}
        label="Original zero · Z"
        selected={[]}
        onSelection={vi.fn()}
        onReadout={vi.fn()}
      />
    </svg>,
  );
  expect(container.querySelector("circle")?.getAttribute("fill")).toBe(
    sequentialColor(4, 1, 20),
  );
});
it("selects exact original society keys with modifiers and exposes a readable SVG glyph", () => {
  const summary = treeMeasurement(fixture()).summarize(["L0"], "X");
  const select = vi.fn(),
    readout = vi.fn();
  render(
    <svg>
      <MeasurementGlyph
        summary={summary}
        label="Original zero · X"
        selected={[]}
        onSelection={select}
        onReadout={readout}
      />
    </svg>,
  );
  fireEvent.click(screen.getByRole("button"), { shiftKey: true });
  expect(select).toHaveBeenCalledWith(["society:a", "society:b"], "toggle");
  expect(readout).toHaveBeenCalledWith(
    expect.stringContaining("Residence A 1 · Residence B 1"),
  );
  fireEvent.keyDown(screen.getByRole("button"), { key: "Enter" });
  expect(select).toHaveBeenLastCalledWith(
    ["society:a", "society:b"],
    "replace",
  );
});
