// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { components } from "../../shared/api/generated";
import { PredictiveGroups, PredictiveMembers } from "./PredictiveGroups";
vi.mock("../samples/FrozenRecordMap", () => ({
  worldViewport: () => ({ x: 0, y: 0, k: 1 }),
  FrozenRecordMap: ({ points, onChoose }: any) => (
    <div>
      {points.map((point: any) => (
        <button
          key={point.key}
          data-role={point.role}
          data-state={point.state}
          onClick={() => onChoose(point.key)}
        >
          {point.name} 地图点
        </button>
      ))}
    </div>
  ),
}));
afterEach(cleanup);
const groups = Array.from({ length: 10 }, (_, i) => ({
  dimension: "family",
  value: `family ${i}`,
  unit: "language",
  denominator: i + 1,
  contribution_indices: [2],
  language_object_keys: ["l"],
  society_object_keys: ["s"],
  event_fraction: {
    median: 0.4,
    interval: [0.1, 0.8],
    interval_probability: 0.95,
    observed: 0.3,
    draws: [0.2, 0.6],
  },
})) as components["schemas"]["PredictiveGroup"][];
it("compares saved intervals on one scale and preserves the exact chosen group across pagination and search", () => {
  const choose = vi.fn();
  render(
    <PredictiveGroups
      groups={groups}
      selected={groups[9]}
      label={(group) => String(group.value)}
      onSelect={choose}
    />,
  );
  expect(screen.getAllByRole("img")).toHaveLength(8);
  expect(
    screen
      .getAllByRole("img")[0]
      .querySelector(".predictive-interval")
      ?.getAttribute("style"),
  ).toContain("width: 70%");
  fireEvent.click(screen.getByRole("button", { name: "下一页组别" }));
  fireEvent.click(screen.getByRole("button", { name: /family 0/ }));
  expect(choose).toHaveBeenCalledWith(groups[0]);
  fireEvent.change(screen.getByLabelText("搜索组别"), {
    target: { value: "family 1" },
  });
  expect(screen.getAllByRole("img")).toHaveLength(1);
});
it("lists the saved original pair and maps only its exact contribution, retaining its source pointer", () => {
  const open = vi.fn();
  const contributions = [
    {
      language_name: "同语言",
      society_name: "组外社会",
      society_object_key: "outside",
      latitude: 10,
      longitude: 20,
    },
    {
      language_name: "同语言",
      society_name: "无坐标社会",
      society_object_key: "missing",
    },
    {
      language_name: "同语言",
      society_name: "本组社会",
      society_object_key: "inside",
      latitude: 10,
      longitude: 20,
    },
  ];
  const { container } = render(
    <PredictiveMembers
      group={groups[0]}
      contributions={contributions}
      openContribution={open}
    />,
  );
  expect(screen.getByText("同语言 → 本组社会")).toBeTruthy();
  expect(screen.queryByText(/组外社会/)).toBeNull();
  const map = container.querySelector("details details")!;
  // Open the native details explicitly; the map is lazy and performs no hidden asset read.
  (map as HTMLDetailsElement).open = true;
  fireEvent(map, new Event("toggle"));
  fireEvent.click(
    screen.getByRole("button", { name: "同语言 → 本组社会 地图点" }),
  );
  expect(screen.queryByRole("button", { name: /组外社会 地图点/ })).toBeNull();
  const marker = screen.getByRole("button", {
    name: "同语言 → 本组社会 地图点",
  });
  expect(marker.getAttribute("data-role")).toBe("society");
  expect(marker.getAttribute("data-state")).toBe("usable");
  fireEvent.click(screen.getByRole("button", { name: "回查所选社会原来源" }));
  expect(open).toHaveBeenCalledWith(2);
});

it("retains a search on local selection and relocates an externally restored group", () => {
  const props = {
    groups,
    label: (group: (typeof groups)[number]) => String(group.value),
    onSelect: vi.fn(),
  };
  const view = render(<PredictiveGroups {...props} selected={groups[0]} />);
  fireEvent.change(screen.getByLabelText("搜索组别"), {
    target: { value: "family 1" },
  });
  fireEvent.click(screen.getByRole("button", { name: /family 1/ }));
  view.rerender(<PredictiveGroups {...props} selected={groups[1]} />);
  expect((screen.getByLabelText("搜索组别") as HTMLInputElement).value).toBe(
    "family 1",
  );
  view.rerender(<PredictiveGroups {...props} selected={groups[9]} />);
  expect((screen.getByLabelText("搜索组别") as HTMLInputElement).value).toBe(
    "",
  );
  expect(
    screen
      .getByRole("button", { name: /family 9/ })
      .getAttribute("aria-pressed"),
  ).toBe("true");
});

it("shortens weighted display while keeping tiny nonzero values visible", () => {
  const weighted = {
    ...groups[0],
    denominator_kind: "original_contribution_weight_sum" as const,
    denominator: 0.000000123456789,
  };
  render(
    <PredictiveGroups
      groups={[weighted]}
      selected={weighted}
      label={() => "weighted"}
      onSelect={vi.fn()}
    />,
  );
  const denominator = screen.getByText(/原贡献权重和 · 1.235e-7/);
  expect(denominator.textContent).toContain("1.235e-7");
  expect(denominator.getAttribute("title")).toBeNull();
});
