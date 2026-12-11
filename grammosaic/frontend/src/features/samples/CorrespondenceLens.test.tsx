// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { ExplorationResult } from "../../shared/api/workspace";
import {
  availabilityColors,
  sequentialColor,
} from "../../shared/scientificVisuals";
import { CorrespondenceLens } from "./CorrespondenceLens";
afterEach(cleanup);
const observation = (
  object_key: string,
  variable_id: string,
  value: string | null,
  status = "usable",
) => ({
  object_key,
  variable_id,
  value,
  status,
  name:
    object_key === "L"
      ? "Language Alpha"
      : object_key === "S1"
        ? "Society One"
        : "Society Two",
  unit:
    variable_id === "Y"
      ? "original_language_record"
      : "original_society_record",
  observation_id: `${object_key}-${variable_id}`,
  unit_observation_count: 1,
  unit_usable: status === "usable",
  latitude: null,
  longitude: null,
  source: "Source",
  raw_value: value,
  raw_record: { original: true },
});
function fixture() {
  return {
    variables: ["Y", "X1", "X2"].map((variable_id) => ({
      variable_id,
      unit:
        variable_id === "Y"
          ? "original_language_record"
          : "original_society_record",
      measurement: {
        id: variable_id,
        name: variable_id,
        definition: `Definition ${variable_id}`,
        value_domain: { categories: [] },
      },
      distribution_kind: "nominal",
    })),
    observations: [
      observation("L", "Y", "Language response"),
      observation("S1", "X1", "First value"),
      observation("S1", "X2", null, "unknown"),
      observation("S2", "X1", null, "source_missing"),
      observation("S2", "X2", "Second value"),
    ],
    descriptive: {
      sample_sites: ["S1", "S2"].map((society_key) => ({
        language_key: "L",
        society_key,
        object_keys: ["L", society_key],
        common_usable: false,
        complete_societies: 0,
        weight: 0,
        name: society_key,
        latitude: null,
        longitude: null,
        reasons: {},
      })),
    },
  } as unknown as ExplorationResult;
}
const props = (data = fixture()) => ({
  data,
  languageKey: "L",
  selected: [] as string[],
  onSelection: vi.fn(),
  name: (key: string) => key,
});
it("keeps one language response and complementary society missingness on the actual societies", () => {
  render(<CorrespondenceLens {...props()} />);
  expect(screen.getAllByText("Language response")).toHaveLength(1);
  expect(screen.getByText(/当前范围 2 个对应社会 · 共同可用 0/)).toBeTruthy();
  const first = screen
    .getByRole("button", { name: "Society One" })
    .closest("article")!;
  const second = screen
    .getByRole("button", { name: "Society Two" })
    .closest("article")!;
  fireEvent.change(screen.getByRole("combobox", { name: "社会测量" }), {
    target: { value: "X2" },
  });
  expect(within(first).getByText("来源标为未知")).toBeTruthy();
  fireEvent.change(screen.getByRole("combobox", { name: "社会测量" }), {
    target: { value: "X1" },
  });
  expect(within(second).getByText("来源缺失")).toBeTruthy();
  expect(within(first).queryByText("Second value")).toBeNull();
  expect(screen.getByText(/无语言坐标/)).toBeTruthy();
  fireEvent.click(screen.getByText("原观察与全部测量（本页社会）"));
  expect(screen.getByText("原值：First value")).toBeTruthy();
  expect(
    screen
      .getByRole("img", { name: "原语言与社会对应连线" })
      .querySelectorAll("path"),
  ).toHaveLength(2);
});
it("selects exact local site keys with replace and modifier-toggle semantics", () => {
  const input = props();
  input.selected = ["L", "S1"];
  render(<CorrespondenceLens {...input} />);
  expect(
    screen
      .getByRole("button", { name: "Society One" })
      .getAttribute("aria-pressed"),
  ).toBe("true");
  expect(
    screen
      .getByRole("button", { name: "Society Two" })
      .getAttribute("aria-pressed"),
  ).toBe("false");
  fireEvent.click(screen.getByRole("button", { name: "Society One" }));
  fireEvent.click(screen.getByRole("button", { name: "Society Two" }), {
    shiftKey: true,
  });
  expect(input.onSelection.mock.calls).toEqual([
    [["L", "S1"], "replace"],
    [["L", "S2"], "toggle"],
  ]);
});
it("shows duplicate language originals as unresolved instead of choosing one", () => {
  const data = fixture();
  data.observations.push({
    ...data.observations[0],
    observation_id: "duplicate",
    value: "Other response",
    unit_observation_count: 2,
  });
  render(<CorrespondenceLens {...props(data)} />);
  expect(screen.getByText("多个原观察，未确定")).toBeTruthy();
  expect(screen.getByText("Language response")).toBeTruthy();
  expect(screen.getByText("Other response")).toBeTruthy();
});
it("retains an unpaired language and does not invent society positions", () => {
  const data = fixture();
  data.descriptive.sample_sites = [
    {
      ...data.descriptive.sample_sites![0],
      society_key: null,
      object_keys: ["L"],
    },
  ];
  render(<CorrespondenceLens {...props(data)} />);
  expect(screen.getByText(/已保留无社会连接的语言/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Society One" })).toBeNull();
  expect(screen.getByText("Language response")).toBeTruthy();
});
it("uses saved weights and complete counts, preserving unknown common availability", () => {
  const data = fixture();
  const site = data.descriptive.sample_sites![0];
  site.weight = 0.25;
  site.complete_societies = 4;
  site.common_usable = true;
  render(<CorrespondenceLens {...props(data)} />);
  expect(screen.getByText("贡献权重 1/4")).toBeTruthy();
  expect(screen.getByText("贡献权重 1/4").getAttribute("title")).toContain(
    "完整社会数 4",
  );
  expect(screen.queryByText("无社会坐标")).toBeNull();
});
it("pages society records and measurement columns without losing the language header", () => {
  const data = fixture();
  for (let index = 3; index <= 7; index += 1) {
    data.descriptive.sample_sites!.push({
      ...data.descriptive.sample_sites![0],
      society_key: `S${index}`,
      object_keys: ["L", `S${index}`],
      name: `Additional society ${index}`,
    });
  }
  data.variables.push(
    { ...data.variables[1], variable_id: "X3" },
    { ...data.variables[1], variable_id: "X4" },
  );
  render(<CorrespondenceLens {...props(data)} />);
  expect(
    screen.queryByRole("button", { name: "Additional society 7" }),
  ).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "下一组社会" }));
  expect(
    screen.getByRole("button", { name: "Additional society 7" }),
  ).toBeTruthy();
  expect(screen.getAllByText("Language response")).toHaveLength(1);
  fireEvent.change(screen.getByRole("combobox", { name: "社会测量" }), {
    target: { value: "X4" },
  });
  expect(screen.getAllByText("X4").length).toBeGreaterThan(0);
  expect(screen.getAllByText("当前读取未含原观察").length).toBeGreaterThan(0);
});
it("labels source categories outside the common sample and never fabricates selection keys", () => {
  const data = fixture();
  data.variables[1].measurement!.value_domain = {
    declared_scale: null,
    unit: null,
    categories: [{ code: "First value", label: "Source category label" }],
  };
  data.descriptive.sample_sites![0].object_keys = [];
  const input = props(data);
  render(<CorrespondenceLens {...input} />);
  expect(screen.getAllByText("Source category label").length).toBeGreaterThan(
    0,
  );
  expect(screen.queryByText("First value")).toBeNull();
  const button = screen.getByRole("button", { name: "Society One" });
  expect(button.hasAttribute("disabled")).toBe(true);
  fireEvent.click(button);
  expect(input.onSelection).not.toHaveBeenCalled();
  expect(screen.getAllByText(/^非共同可用/)).toHaveLength(2);
  expect(screen.queryByRole("button", { name: "下一组社会" })).toBeNull();
});

it("keeps a common numeric axis across society pages and never positions duplicate observations", () => {
  const data = fixture();
  data.variables[1].measurement!.value_domain = {
    declared_scale: "continuous",
    unit: null,
    categories: [],
  };
  data.variables[1].distribution_kind = "continuous";
  data.observations = data.observations.filter(
    (row) => row.variable_id !== "X1",
  );
  for (let index = 1; index <= 7; index += 1) {
    if (index > 2)
      data.descriptive.sample_sites!.push({
        ...data.descriptive.sample_sites![0],
        society_key: `S${index}`,
        object_keys: ["L", `S${index}`],
        name: `Society ${index}`,
      });
    data.observations.push({
      ...data.observations[0],
      object_key: `S${index}`,
      variable_id: "X1",
      unit: "original_society_record",
      observation_id: `S${index}-X1`,
      value: index * 10,
      name:
        index === 1
          ? "Society One"
          : index === 2
            ? "Society Two"
            : `Society ${index}`,
    });
  }
  data.observations.push({
    ...data.observations.find(
      (row) => row.object_key === "S2" && row.variable_id === "X1",
    )!,
    observation_id: "duplicate",
  });
  render(<CorrespondenceLens {...props(data)} />);
  expect(screen.getByLabelText("连续值 10；范围 10 至 70")).toBeTruthy();
  const second = screen
    .getByRole("button", { name: "Society Two" })
    .closest("article")!;
  expect(within(second).getByText("多个原观察，未确定")).toBeTruthy();
  expect(second.querySelector(".correspondence-axis")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "下一组社会" }));
  expect(screen.getByLabelText("连续值 70；范围 10 至 70")).toBeTruthy();
});

it("uses the map’s original-variable bounds and shared observation colors", () => {
  const data = fixture();
  data.observations[0].value = 5;
  data.observations[1].value = 10;
  data.descriptive.variables = [
    {
      variable_id: "Y",
      kind: "continuous",
      numeric: { minimum: 0, maximum: 10 },
    },
    {
      variable_id: "X1",
      kind: "continuous",
      numeric: { minimum: 0, maximum: 40 },
    },
  ] as ExplorationResult["descriptive"]["variables"];
  const { container } = render(<CorrespondenceLens {...props(data)} />);
  const cssColor = (color: string) => {
    const mark = document.createElement("i");
    mark.style.background = color;
    return mark.style.backgroundColor;
  };
  const language = container.querySelector<HTMLElement>(
    ".correspondence-language-value summary i",
  );
  const dot = screen
    .getByLabelText("连续值 10；范围 0 至 40")
    .querySelector("i");
  expect(dot?.style.left).toBe("25%");
  expect(dot?.style.backgroundColor).toBe(cssColor(sequentialColor(10, 0, 40)));
  expect(language?.style.backgroundColor).toBe(
    cssColor(sequentialColor(5, 0, 10)),
  );
  expect(
    container.querySelector<HTMLElement>(
      '[data-state="unavailable"] .correspondence-swatch',
    )?.style.backgroundColor,
  ).toBe(cssColor(availabilityColors.unavailable));
});

it("does not show another language's sites or invent missing source observations", () => {
  const data = fixture();
  data.descriptive.sample_sites!.push({
    ...data.descriptive.sample_sites![0],
    language_key: "other",
    society_key: "foreign",
    name: "Foreign society",
  });
  data.observations = data.observations.filter(
    (row) => row.object_key !== "S1",
  );
  render(<CorrespondenceLens {...props(data)} />);
  expect(screen.queryByRole("button", { name: "Foreign society" })).toBeNull();
  const first = screen.getByRole("button", { name: "S1" }).closest("article")!;
  expect(within(first).getByText("当前读取未含原观察")).toBeTruthy();
});

it("shows exact fractional weights and formats decimal display", () => {
  const data = fixture();
  data.descriptive.sample_sites![0].weight = 1 / 17;
  data.descriptive.sample_sites![0].complete_societies = 17;
  data.descriptive.sample_sites![1].weight = 0.123456789;
  data.descriptive.sample_sites![1].complete_societies = 17;
  render(<CorrespondenceLens {...props(data)} />);
  expect(screen.getByText("贡献权重 1/17").title).toContain("0.059");
  expect(screen.getByText("贡献权重 0.123").title).toContain("0.123");
});

it("reads source code descriptions by exact raw code without inventing scientific labels", () => {
  const data = fixture();
  data.variables[0].measurement!.value_domain = {
    declared_scale: null,
    unit: null,
    categories: [{ code: "GB059-0", label: "0", description: "absent" }],
  };
  data.observations[0].value = "0";
  data.observations[0].raw_code = "GB059-0";
  render(<CorrespondenceLens {...props(data)} />);
  expect(screen.getByText("0 · absent")).toBeTruthy();
  expect(screen.getByText("原值：Language response")).toBeTruthy();
});
