// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { codeApi, type CodeArtifact } from "../../shared/api/code";
import { SamplingResultView } from "./SamplingResultView";
import { inclusionCounts, readResampling, samplingScale } from "./resampling";
import { RESEARCH_ATTACHMENT_EVENT } from "../../shared/ResearchElement";

const frame = "language,glottocode\nA,aaaa1111\nB,bbbb1111\nC,cccc1111";
const rows =
  'scheme,draw,quantity,estimate,reason,member_rows,baseline,neutral\na,1,平均差,-0.1,,"[2,0,2]",0.2,0\na,2,平均差,0.2,,[1],0.2,0\nb,1,平均差,,地区名额不足,[],0.2,0';
function artifact(name: string): CodeArtifact {
  return {
    name,
    url: "/" + name,
    sha256: name,
    media_type: "text/csv",
    size: 100,
    origin: "execution",
  };
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it("keeps source row identity, multiplicity and missed quotas on a shared scale", () => {
  const result = readResampling(rows, frame);
  expect(result.draws[0].members).toEqual([2, 0, 2]);
  expect(inclusionCounts(result.draws, result.frame.length)).toEqual([1, 1, 1]);
  expect(result.draws[2].estimate).toBeNull();
  const scale = samplingScale(result.draws, [result.baseline, result.neutral])!;
  expect(scale.bin(-0.1)).toBe(0);
  expect(scale.bin(0.2)).toBe(scale.bins - 1);
  expect(() => readResampling(rows.replace("[1]", "[3]"), frame)).toThrow(
    /成员表/,
  );
});

it("opens the saved draw selection at its original row and can discuss a failed attempt", async () => {
  vi.spyOn(codeApi, "text").mockImplementation(async (url) =>
    url.includes(".draws.") ? rows : frame,
  );
  render(
    <SamplingResultView
      researchId="r"
      runId="run"
      artifact={artifact("contrast.draws.csv")}
      members={artifact("contrast.members.csv")}
      rowIndices={[2]}
    />,
  );
  expect(await screen.findByText("地区名额不足")).toBeTruthy();
  expect(screen.queryByRole("button", { name: /地图与谱系/ })).toBeNull();
  const attached = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, attached, { once: true });
  fireEvent.click(screen.getByText("讨论本轮"));
  expect(attached.mock.calls[0][0].detail.references[0].row_indices).toEqual([
    2,
  ]);
});

it("selects a bin, inspects its actual members and reports inclusion against just those attempts", async () => {
  vi.spyOn(codeApi, "text").mockImplementation(async (url) =>
    url.includes(".draws.") ? rows : frame,
  );
  render(
    <SamplingResultView
      researchId="r"
      runId="run"
      artifact={artifact("contrast.draws.csv")}
      members={artifact("contrast.members.csv")}
    />,
  );
  const low = await screen.findByRole("button", { name: /^-0.1 至 .*，1 轮$/ });
  fireEvent.click(low);
  fireEvent.click(screen.getByText("本轮成员名单"));
  const table = screen.getByRole("table", { name: "本轮成员名单" });
  expect(within(table).getAllByText("C")).toHaveLength(2);
  fireEvent.click(screen.getByText("成员入样频率"));
  expect(screen.getByText(/分母为当前选中的 1 轮/)).toBeTruthy();
  expect(screen.getAllByText("100%")).toHaveLength(2);
});

it("reports a missing referenced draw instead of opening the remaining one", async () => {
  vi.spyOn(codeApi, "text").mockImplementation(async (url) =>
    url.includes(".draws.") ? rows : frame,
  );
  render(
    <SamplingResultView
      researchId="r"
      runId="run"
      artifact={artifact("contrast.draws.csv")}
      members={artifact("contrast.members.csv")}
      rowIndices={[1, 8]}
    />,
  );
  expect((await screen.findByRole("alert")).textContent).toContain(
    "原引用中的轮次",
  );
  expect(screen.queryByText("讨论本轮")).toBeNull();
});
