// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import {
  normalInterval,
  pcSigmaRate,
  NormalPriorPreview,
  PcSigmaPriorPreview,
  SpdeRangePriorPreview,
  PriorEditor,
} from "./ReadablePrior";
afterEach(cleanup);
it("derives central Normal intervals and rejects incomplete drafts", () => {
  expect(normalInterval(1, 2)?.[0]).toBeCloseTo(-2.919927969);
  expect(normalInterval(1, 2)?.[1]).toBeCloseTo(4.919927969);
  expect(normalInterval("", 2)).toBeNull();
  expect(normalInterval(0, 0)).toBeNull();
  expect(pcSigmaRate(1, 0.05)).toBeCloseTo(-Math.log(0.05));
  expect(pcSigmaRate(1, 1)).toBeNull();
});
it("explains reference probability rather than population prevalence", () => {
  render(<NormalPriorPreview kind="intercept" center="0" sd="1" />);
  expect(screen.getByText(/12\.347%–87\.653%/)).toBeTruthy();
  expect(screen.getByText(/不是全样本事件率/)).toBeTruthy();
  expect(screen.getByRole("img", { name: /共同截距/ })).toBeTruthy();
});
it("keeps category pairwise and PC scale interpretations distinct", () => {
  render(
    <>
      <NormalPriorPreview kind="pairwise" center={0} sd={1} />
      <PcSigmaPriorPreview
        sigma={1}
        probability={0.05}
        subject="语系关系偏差"
      />
      <SpdeRangePriorPreview rangeKm={500} probability={0.05} />
    </>,
  );
  expect(screen.getByText(/任意指定类别对.*OR/)).toBeTruthy();
  expect(screen.getByText(/零和联合先验/)).toBeTruthy();
  expect(screen.getByText(/标准差超过 1.*5%/)).toBeTruthy();
  expect(screen.getByText(/不是单个效应的区间/)).toBeTruthy();
  expect(screen.getByText(/范围小于 500 km/)).toBeTruthy();
});
it("discloses precise controls without changing configuration", () => {
  const { container } = render(
    <PriorEditor>
      <input aria-label="precise" defaultValue="1" />
    </PriorEditor>,
  );
  expect(container.querySelector("details")?.open).toBe(false);
});
