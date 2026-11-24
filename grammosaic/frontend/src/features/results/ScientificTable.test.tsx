// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { ScientificValue } from "./ScientificTable";
afterEach(cleanup);
it("reads scalar, original arrays and formatted posterior values without technical identity", () => {
  const { rerender } = render(<ScientificValue value={0} />);
  expect(screen.getByText("0")).toBeTruthy();
  rerender(<ScientificValue value={[1, 2]} />);
  expect(screen.getByRole("table")).toBeTruthy();
  expect(screen.getByText("2", { selector: "td:last-child" })).toBeTruthy();
  rerender(
    <ScientificValue
      value={{
        median: 0.123456789,
        q025: -0.0000001234567,
        q975: 2,
        input_id: "hidden-input",
        pointer: "/hidden",
      }}
    />,
  );
  expect(screen.getByText("0.123 [-1.235e-7, 2]")).toBeTruthy();
  expect(screen.queryByText("hidden-input")).toBeNull();
  expect(screen.queryByText("/hidden")).toBeNull();
});
it("reads original category labels and reports unsupported source payload explicitly", () => {
  const { rerender } = render(
    <ScientificValue value={{ code: "A", label: "原类别甲" }} />,
  );
  expect(screen.getByText("原类别甲")).toBeTruthy();
  rerender(<ScientificValue value={{ input_id: "technical-only" }} />);
  expect(screen.getByRole("status").textContent).toContain(
    "未提供可读科学字段",
  );
});
it("formats decoded numeric observations and preserves identical category text", () => {
  const { rerender } = render(
    <ScientificValue value={{ value: "1.234567", numeric_value: 1.234567 }} />,
  );
  expect(screen.getByText("1.235")).toBeTruthy();
  rerender(<ScientificValue value={{ code_id: "1.234567", label: "甲" }} />);
  expect(screen.getByText("1.234567")).toBeTruthy();
});
