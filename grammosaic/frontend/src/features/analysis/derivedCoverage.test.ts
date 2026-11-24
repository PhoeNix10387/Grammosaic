import { expect, it } from "vitest";
import {
  applicationDescription,
  estimationDescription,
} from "./derivedCoverage";

it("distinguishes unknown, inapplicable and explicitly empty estimation", () => {
  expect(
    estimationDescription({ estimation_status: "not_applicable" }),
  ).toContain("不适用");
  expect(estimationDescription({ estimation_members: ["output"] })).toBe(
    "参数估计：未提供",
  );
  expect(
    estimationDescription({
      estimation_status: "estimated",
      estimation_members: [],
    }),
  ).toBe("参数估计成员：0");
  expect(applicationDescription(null)).toBe("应用对象：未提供");
  expect(applicationDescription([])).toBe("应用对象：0");
});
