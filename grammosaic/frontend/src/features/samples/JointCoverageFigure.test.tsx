// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { JointCoverageFigure } from "./JointCoverageFigure";

afterEach(cleanup);

it("keeps equal-sized lists distinguishable and opens the selected pairing", () => {
  const onOpen = vi.fn();
  const rows = ["沿海名单", "内陆名单"].map((title, i) => ({
    result_ref: `result:${i}`,
    collection: "dplace-dataset-ea",
    measurement_ids: ["grambank:GB043", "dplace:EA076"],
    languages: 1,
    societies: 1,
    contributions: 1,
    actual_pairs: 2,
    member_list_title: title,
    query: {
      variables: ["a", "b"],
      member_list_ref: `members:${i}`,
      pairing_from: { sample_ref: "origin", scenario_ref: "alternative" },
      offset: 0,
      limit: 100,
    },
  }));
  render(
    <JointCoverageFigure
      figure={{ rows, recommended_ref: "result:1", caption: "两份名单" }}
      onOpen={onOpen}
    />,
  );
  expect(
    screen.getByRole("button", { name: /沿海名单/ }).textContent,
  ).toContain("1 / 2");
  const second = screen.getByRole("button", { name: /内陆名单，调整后配对/ });
  expect(second.getAttribute("aria-label")).toContain(
    "1 个语言条目，1 个社会，2 个配对中 1 个可用，建议先看",
  );
  expect(second.textContent).toContain("建议先看");
  fireEvent.click(second);
  expect(onOpen).toHaveBeenCalledWith({
    kind: "exploration",
    query: rows[1].query,
    reading: { view: "missing" },
  });
});
